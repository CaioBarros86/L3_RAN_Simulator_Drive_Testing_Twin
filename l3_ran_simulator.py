from __future__ import annotations

import argparse, hashlib, json, math, sys, time, os, shutil, uuid, zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import yaml
from scipy.spatial import cKDTree

from fault_catalog import LTE_FAULTS


SIMULATOR_VERSION = "1.8.0-validated-plausibility"
ENGINE_ID = "unified_state_machine_v1_8"
SCHEMA_VERSION = "1.8.0"
GUI_SCHEMA_VERSION = "1.8.0"

REQUIRED_GROUND_TRUTH_COLUMNS = {
    "run_id", "simulator_version", "engine_id", "schema_version", "radio_environment_hash",
    "route_point_id", "timestamp", "latitude", "longitude", "technology", "rrc_state",
    "l3_event_type", "service_event_type", "fault_event_type", "volte_call_state",
    "ims_registration_state", "sip_dialog_state", "qci1_bearer_state", "voice_service_available",
    "ftp_dl_state", "ftp_ul_state", "ftp_dl_progress_bytes", "ftp_ul_progress_bytes",
    "ftp_dl_restart_count", "ftp_ul_restart_count", "serving_earfcn", "serving_pci", "band",
    "cell_tx_power_dbm", "ue_tx_power_dbm", "serving_rsrp_true_dbm", "rsrq_db", "sinr_db",
    "cqi", "bler_dl_pct", "bler_ul_pct", "timing_advance", "timing_advance_distance_m",
    "throughput_dl_mbps", "throughput_ul_mbps", "latency_ms", "jitter_ms", "packet_loss_pct",
    "rtp_packet_loss_pct", "rtp_jitter_ms", "handover_interruption_active", "recovery_factor",
    "susceptibility_score", "susceptibility_rf", "susceptibility_service", "susceptibility_load",
    "radio_link_state", "rrc_reestablishment_state", "voice_interruption_ms", "event_origin",
    "fault_id", "fault_instance_id", "data_quality_flag"
}

OBSERVED_DRIVE_TEST_COLUMNS = [
    "run_id", "simulator_version", "engine_id", "schema_version", "route_point_id", "timestamp",
    "latitude", "longitude", "distance_cumulative_m", "technology", "rrc_state", "call_status",
    "l3_event_type", "service_event_type", "fault_event_type", "event_type", "serving_cell_key",
    "serving_rsrp_observed_dbm", "rsrq_db", "sinr_db", "cqi", "bler_dl_pct", "bler_ul_pct",
    "timing_advance", "ue_tx_power_dbm", "serving_earfcn", "serving_pci", "band",
    "throughput_dl_mbps", "throughput_ul_mbps", "latency_ms", "jitter_ms", "packet_loss_pct",
    "rtp_packet_loss_pct", "rtp_jitter_ms", "volte_call_state", "ims_registration_state",
    "sip_dialog_state", "qci1_bearer_state", "voice_service_available", "ftp_dl_state", "ftp_ul_state",
    "ftp_dl_progress_bytes", "ftp_ul_progress_bytes", "ftp_dl_restart_count", "ftp_ul_restart_count",
    "cell_load_pct", "coverage_quality", "handover_interruption_active", "recovery_factor",
    "susceptibility_score", "susceptibility_rf", "susceptibility_service", "susceptibility_load",
    "radio_link_state", "rrc_reestablishment_state", "voice_interruption_ms", "event_origin",
    "fault_id", "fault_instance_id", "fault_notes", "data_quality_flag"
]

R_EARTH_KM = 6371.0088
LTE_BANDS = [
    (1,0,0,599,2110.0),(2,600,600,1199,1930.0),(3,1200,1200,1949,1805.0),
    (4,1950,1950,2399,2110.0),(5,2400,2400,2649,869.0),(7,2750,2750,3449,2620.0),
    (8,3450,3450,3799,925.0),(12,5010,5010,5179,729.0),(13,5180,5180,5279,746.0),
    (17,5730,5730,5849,734.0),(20,6150,6150,6449,791.0),(25,8040,8040,8689,1930.0),
    (26,8690,8690,9039,859.0),(28,9210,9210,9659,758.0),(38,37750,37750,38249,2570.0),
    (40,38650,38650,39649,2300.0),(41,39650,39650,41589,2496.0),
]
CQI_THRESHOLDS = [-6,-4.5,-3,-1,1,3,5,7,9,11,13,15,17,19,21]
CQI_EFF = [0.0,0.15,0.23,0.38,0.60,0.88,1.18,1.48,1.91,2.41,2.73,3.32,3.90,4.52,5.12,5.55]


def sha256_file(path: Path) -> str:
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1<<20),b''): h.update(b)
    return h.hexdigest()

def stable_hash(obj: Any)->str:
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

def haversine_km(lat1,lon1,lat2,lon2):
    p1=np.radians(lat1); p2=np.radians(lat2); dp=p2-p1; dl=np.radians(lon2-lon1)
    a=np.sin(dp/2)**2+np.cos(p1)*np.cos(p2)*np.sin(dl/2)**2
    return 2*R_EARTH_KM*np.arctan2(np.sqrt(a),np.sqrt(np.maximum(1-a,0)))

def xyz(lat,lon):
    p=np.radians(lat); l=np.radians(lon); c=np.cos(p)
    return np.column_stack((c*np.cos(l),c*np.sin(l),np.sin(p)))

def bearing_deg(lat1,lon1,lat2,lon2):
    p1=math.radians(lat1); p2=np.radians(lat2); dl=np.radians(lon2-lon1)
    y=np.sin(dl)*np.cos(p2); x=np.cos(p1)*np.sin(p2)-np.sin(p1)*np.cos(p2)*np.cos(dl)
    return (np.degrees(np.arctan2(y,x))+360)%360

def earfcn_info(n:int):
    for band,off,n0,n1,f0 in LTE_BANDS:
        if n0<=n<=n1: return band, f0+0.1*(n-off)
    raise ValueError(f'EARFCN LTE não reconhecido: {n}')

def _read_geojson(path:Path,spacing_m:float)->pl.DataFrame:
    obj=json.loads(path.read_text(encoding='utf-8')); pts=[]
    def line(coords):
        for j in range(len(coords)-1):
            lon1,lat1=map(float,coords[j][:2]); lon2,lat2=map(float,coords[j+1][:2])
            d=float(haversine_km(lat1,lon1,np.array([lat2]),np.array([lon2]))[0]*1000)
            pieces=max(1,int(math.ceil(d/spacing_m))) if spacing_m>0 else 1
            for k in range(pieces):
                f=k/pieces; pts.append((lat1+(lat2-lat1)*f,lon1+(lon2-lon1)*f,None))
        lon,lat=map(float,coords[-1][:2]); pts.append((lat,lon,None))
    def geom(g,prop=None):
        if not g:return
        prop=prop or {}; typ=g.get('type'); c=g.get('coordinates')
        if typ=='Point': pts.append((float(c[1]),float(c[0]),prop.get('timestamp')))
        elif typ=='MultiPoint':
            for p in c: pts.append((float(p[1]),float(p[0]),None))
        elif typ=='LineString': line(c)
        elif typ=='MultiLineString':
            for x in c: line(x)
        elif typ=='GeometryCollection':
            for x in g.get('geometries',[]): geom(x,prop)
    typ=obj.get('type')
    if typ=='FeatureCollection':
        for f in obj.get('features',[]): geom(f.get('geometry'),f.get('properties'))
    elif typ=='Feature': geom(obj.get('geometry'),obj.get('properties'))
    else: geom(obj)
    if len(pts)<2: raise ValueError('GeoJSON não gerou ao menos dois pontos.')
    return pl.DataFrame({'route_point_id':range(len(pts)),'latitude':[x[0] for x in pts],'longitude':[x[1] for x in pts],'timestamp':[x[2] for x in pts]})

def read_table(path:Path,sheet=None,spacing_m=10.0):
    s=path.suffix.lower()
    if s in {'.geojson','.json'}: return _read_geojson(path,spacing_m)
    if s=='.csv': return pl.read_csv(path,try_parse_dates=True)
    if s=='.parquet': return pl.read_parquet(path)
    if s in {'.xlsx','.xlsm'}:
        kw={'engine':'calamine'}
        if sheet: kw['sheet_name']=sheet
        return pl.read_excel(path,**kw)
    raise ValueError(f'Formato não suportado: {s}')

def normalize(df,aliases):
    lower={c.strip().lower():c for c in df.columns}; ren={}
    for canon,alts in aliases.items():
        for x in [canon,*alts]:
            if x.strip().lower() in lower: ren[lower[x.strip().lower()]]=canon; break
    return df.rename(ren)

@dataclass(frozen=True)
class SimCfg:
    raw:dict[str,Any]
    def get(self,s,k,d): return self.raw.get(s,{}).get(k,d)
    @property
    def seed(self): return int(self.get('simulation','random_seed',20260619))

def prepare_route(path:Path,cfg:SimCfg,sheet=None,spacing_m=10.0):
    df=normalize(read_table(path,sheet,spacing_m),{'latitude':['Latitude','lat'],'longitude':['Longitude','lon','lng'],'timestamp':['Timestamp','time','datetime'],'route_point_id':['Route Point ID','point_id','id']})
    if not {'latitude','longitude'}<=set(df.columns): raise ValueError('Rota sem latitude/longitude.')
    if 'route_point_id' not in df.columns: df=df.with_row_index('route_point_id')
    if 'timestamp' not in df.columns: df=df.with_columns(pl.lit(None).cast(pl.String).alias('timestamp'))
    df=df.with_columns(pl.col('route_point_id').cast(pl.Int64),pl.col('latitude').cast(pl.Float64),pl.col('longitude').cast(pl.Float64)).drop_nulls(['latitude','longitude']).sort('route_point_id')
    if df.height<2: raise ValueError('Rota deve possuir ao menos dois pontos.')
    if df.filter((pl.col('latitude').abs()>90)|(pl.col('longitude').abs()>180)).height: raise ValueError('Coordenadas inválidas.')
    # distância acumulada
    lats=df['latitude'].to_numpy(); lons=df['longitude'].to_numpy(); steps=np.zeros(df.height)
    if df.height>1: steps[1:]=haversine_km(lats[:-1],lons[:-1],lats[1:],lons[1:])*1000
    cumulative=np.cumsum(steps)
    mode=str(cfg.get('mobility','timestamp_mode','source'))
    timestamps=df['timestamp'].to_list()
    has_source=any(x not in (None,'') for x in timestamps)
    if mode!='source' or not has_source:
        start_raw=str(cfg.get('mobility','start_datetime','2026-01-15T12:00:00+00:00'))
        start=datetime.fromisoformat(start_raw)
        if mode=='fixed_interval':
            interval=max(float(cfg.get('mobility','sample_interval_seconds',1.0)),0.001)
            timestamps=[(start+timedelta(seconds=i*interval)).isoformat() for i in range(df.height)]
        elif mode=='speed_based':
            speed=max(float(cfg.get('mobility','average_speed_kmh',40.0))/3.6,0.1)
            # Rotas reais podem conter pontos consecutivos com coordenadas idênticas.
            # A distância acumulada não avança nesses casos e produziria timestamps iguais.
            # Preservamos o tempo físico calculado pela distância, mas garantimos uma
            # resolução mínima configurável para que a sequência permaneça estritamente
            # crescente e utilizável por jitter, recuperação e auditoria.
            min_step_ms=max(float(cfg.get('mobility','minimum_timestamp_step_ms',1.0)),0.001)
            parsed=[]
            previous=None
            for d in cumulative:
                current=start+timedelta(seconds=float(d/speed))
                if previous is not None and current <= previous:
                    current=previous+timedelta(milliseconds=min_step_ms)
                parsed.append(current)
                previous=current
            timestamps=[x.isoformat() for x in parsed]
        elif mode=='none': timestamps=[None]*df.height
        elif not has_source: timestamps=[None]*df.height
    return df.with_columns(pl.Series('timestamp',timestamps),pl.Series('distance_from_previous_m',steps),pl.Series('distance_cumulative_m',cumulative))

def prepare_ran(path:Path,sheet=None):
    aliases={'enodeb_id':['EnodebID','eNodeB ID','eNodeBId'],'cell_id':['ID Célula','Cell ID','Local Cell ID'],'cell_key':['Cell Key','CellName','Cell Name'],'latitude':['Latitude Decimal','Latitude','lat'],'longitude':['Longitude Decimal','Longitude','lon'],'azimuth_deg':['Azimute','Azimuth'],'electrical_tilt_deg':['Tilt Eletrico','Tilt Elétrico','Electrical Tilt'],'mechanical_tilt_deg':['Tilt Mecanico','Tilt Mecânico'],'antenna_height_m':['Altura','Height'],'earfcn':['DlEarfcn','EARFCN'],'pci':['PCI'],'tac':['TAC'],'cell_tx_power_dbm':['Tx Power','Cell Tx Power','cell_tx_power_dbm'],'reference_power_dbm':['Reference Power dBm','RS Power'],'antenna_gain_dbi':['Ganho Antena','Antenna Gain'],'cable_loss_db':['Perda Cabo','Cable Loss']}
    df=normalize(read_table(path,sheet),aliases)
    req={'enodeb_id','cell_id','latitude','longitude','azimuth_deg','electrical_tilt_deg','antenna_height_m','earfcn','pci'}
    miss=req-set(df.columns)
    if miss: raise ValueError(f'Base RAN sem colunas: {sorted(miss)}')
    defaults={'mechanical_tilt_deg':0.0,'reference_power_dbm':18.0,'antenna_gain_dbi':15.0,'cable_loss_db':2.0,'cell_tx_power_dbm':46.0}
    for c,v in defaults.items():
        if c not in df.columns: df=df.with_columns(pl.lit(v).alias(c))
    if 'cell_key' not in df.columns: df=df.with_columns((pl.col('enodeb_id').cast(pl.String)+'-'+pl.col('cell_id').cast(pl.String)).alias('cell_key'))
    fcols=['latitude','longitude','azimuth_deg','electrical_tilt_deg','mechanical_tilt_deg','antenna_height_m','reference_power_dbm','antenna_gain_dbi','cable_loss_db','cell_tx_power_dbm']
    df=df.with_columns([pl.col(c).cast(pl.Float64) for c in fcols]+[pl.col('earfcn').cast(pl.Int64),pl.col('pci').cast(pl.Int64),pl.col('cell_key').cast(pl.String)])
    if df['cell_key'].n_unique()!=df.height: raise ValueError('cell_key duplicada.')
    bands=[]; freqs=[]; valid=[]
    for n in df['earfcn'].to_list():
        try:b,f=earfcn_info(int(n));bands.append(b);freqs.append(f);valid.append(True)
        except:bands.append(None);freqs.append(None);valid.append(False)
    return df.with_columns(pl.Series('lte_band',bands),pl.Series('frequency_mhz',freqs),pl.Series('_v',valid)).filter(pl.col('_v')).drop('_v')

class RadioEnvironment:
    def __init__(self,route,ran,cfg):
        self.route,self.ran,self.cfg=route,ran,cfg; self.cells=ran['cell_key'].to_list(); self.cell_to_idx={c:i for i,c in enumerate(self.cells)}
        self.lat=ran['latitude'].to_numpy();self.lon=ran['longitude'].to_numpy();self.az=ran['azimuth_deg'].to_numpy();self.h=np.maximum(ran['antenna_height_m'].to_numpy(),1)
        self.freq=ran['frequency_mhz'].to_numpy();self.earfcn=ran['earfcn'].to_numpy();self.pci=ran['pci'].to_numpy();self.band=ran['lte_band'].to_numpy();self.cell_tx=ran['cell_tx_power_dbm'].to_numpy()
        self.eirp=ran['reference_power_dbm'].to_numpy()+ran['antenna_gain_dbi'].to_numpy()-ran['cable_loss_db'].to_numpy(); self.tree=cKDTree(xyz(self.lat,self.lon))
        self.top_k=min(int(cfg.get('candidate_selection','top_k',16)),len(self.cells));self.radius=float(cfg.get('candidate_selection','radius_km',30));self.model=str(cfg.get('propagation','model','cost231_hata'));self.env=str(cfg.get('propagation','environment','urban'))
        self.sigma=float(cfg.get('propagation','shadow_sigma_db',4));self.corr=max(float(cfg.get('propagation','shadow_correlation_distance_m',50)),1);self.hpbw=max(float(cfg.get('antenna','horizontal_beamwidth_deg',65)),1);self.fbr=float(cfg.get('antenna','front_to_back_ratio_db',25)); self.rows=self._build(); self.hash=stable_hash(self.rows)
    def _pl(self,d,idx):
        d=np.maximum(d,0.01);f=self.freq[idx];h=self.h[idx]
        if self.model=='3gpp_uma': return 28+22*np.log10(np.maximum(d*1000,10))+20*np.log10(f/1000)
        corr=3 if self.env=='urban' else 0
        return 46.3+33.9*np.log10(f)-13.82*np.log10(h)+(44.9-6.55*np.log10(h))*np.log10(d)+corr
    def _build(self):
        rng=np.random.default_rng(self.cfg.seed);shadow=np.zeros(len(self.cells));rows=[]
        for pos,r in enumerate(self.route.iter_rows(named=True)):
            lat=float(r['latitude']);lon=float(r['longitude']);q=xyz(np.array([lat]),np.array([lon]))[0];_,idx=self.tree.query(q,k=self.top_k);idx=np.atleast_1d(idx).astype(int)
            dist=haversine_km(lat,lon,self.lat[idx],self.lon[idx]);keep=dist<=self.radius
            if not keep.any():keep[np.argmin(dist)]=True
            idx=idx[keep];dist=dist[keep];step=float(r['distance_from_previous_m']);rho=math.exp(-step/self.corr);innovation=rng.normal(0,self.sigma,len(idx));shadow[idx]=rho*shadow[idx]+math.sqrt(max(1-rho*rho,0))*innovation
            ploss=self._pl(dist,idx);bear=bearing_deg(lat,lon,self.lat[idx],self.lon[idx]);delta=np.abs((bear-self.az[idx]+180)%360-180);aloss=np.minimum(12*(delta/self.hpbw)**2,self.fbr);rsrp=self.eirp[idx]-ploss-aloss+shadow[idx];order=np.argsort(rsrp)[::-1];cand=[]
            for rank,j in enumerate(order):
                ci=int(idx[j]);cand.append({'rank':rank+1,'cell_idx':ci,'cell_key':self.cells[ci],'rsrp_dbm':round(float(rsrp[j]),6),'distance_km':round(float(dist[j]),6),'earfcn':int(self.earfcn[ci]),'pci':int(self.pci[ci]),'band':int(self.band[ci]),'frequency_mhz':float(self.freq[ci]),'cell_tx_power_dbm':float(self.cell_tx[ci]),'path_loss_db':round(float(ploss[j]),6)})
            rows.append({'position':pos,'route_point_id':int(r['route_point_id']),'latitude':lat,'longitude':lon,'timestamp':r['timestamp'],'distance_from_previous_m':step,'distance_cumulative_m':float(r['distance_cumulative_m']),'candidates':cand})
        return rows

class StateMachine:
    def __init__(self, radio, cfg):
        self.radio, self.cfg = radio, cfg
        self.a1=float(cfg.get('events','a1_threshold_dbm',-95)); self.a2=float(cfg.get('events','a2_threshold_dbm',-100)); self.a3=float(cfg.get('events','a3_margin_db',3)); self.a4=float(cfg.get('events','a4_threshold_dbm',-96)); self.a4_action=str(cfg.get('events','a4_action','handover')); self.min_access=float(cfg.get('events','minimum_access_rsrp_dbm',-116)); self.min_connected=float(cfg.get('events','minimum_connected_rsrp_dbm',-120))
        self.bw=float(cfg.get('performance','bandwidth_mhz',20)); self.resource=float(cfg.get('performance','resource_availability',.75)); self.protocol=float(cfg.get('performance','protocol_efficiency',.75)); self.base_latency=float(cfg.get('performance','base_latency_ms',25)); self.noise_figure=float(cfg.get('radio_metrics','noise_figure_db',7)); self.ue_pmax=float(cfg.get('radio_metrics','ue_pmax_dbm',23)); self.p0=float(cfg.get('radio_metrics','ue_power_p0_dbm',-80)); self.alpha=float(cfg.get('radio_metrics','ue_power_alpha',0.8)); self.ho_interrupt=int(cfg.get('dynamics','handover_interruption_points',1)); self.recovery_dist=max(float(cfg.get('dynamics','recovery_distance_m',50)),1)
        self.voice_recovery_points=max(5,int(cfg.get('services','volte_recovery_points',6))); self.dl_size=int(float(cfg.get('services','ftp_download_size_gb',100))*1e9); self.ul_size=int(float(cfg.get('services','ftp_upload_size_gb',1))*1e9)
        self.coverage_confirm=max(1,int(cfg.get('events','coverage_loss_confirmation_points',2))); self.reestablish_min=float(cfg.get('events','rrc_reestablishment_min_rsrp_dbm',-112)); self.reestablish_enabled=bool(cfg.get('events','rrc_reestablishment_enabled',True))
    @staticmethod
    def active(plans,p): return [x for x in plans if int(x['effect_start_point'])<=p<=int(x['effect_end_point'])]
    def simulate(self, plans=None):
        plans=plans or []; serving=None; measurement=False; state='DISCONNECTED'; rows=[]; manifest=[]; prev_latency=None; recovery_origin=None; ho_interrupt_left=0
        volte='IDLE'; ims='DEREGISTERED'; sip='NONE'; qci1='INACTIVE'; voice=False; voice_recovery=None; was_connected=False
        ftp_dl='IDLE'; ftp_ul='IDLE'; dl_bytes=ul_bytes=0.0; dl_restarts=ul_restarts=0; prev_ts=None
        coverage_bad_count=0; radio_link_state='IN_SYNC'; rrc_reestablishment_state='NOT_REQUIRED'; voice_interruption_ms=0.0
        for env in self.radio.rows:
            p=int(env['route_point_id']); cands=env['candidates']; cmap={c['cell_key']:c for c in cands}; active=self.active(plans,p)
            removed={x.get('target_cell') for x in active if x['type']=='missing_neighbor' and x.get('target_cell') and x.get('target_cell')!=serving}; logical=[c for c in cands if c['cell_key'] not in removed]
            prev_serv=serving; source=serving; source_rsrp=cmap.get(serving,{}).get('rsrp_dbm') if serving else None; target=None; target_rsrp=None
            l3_event='Periodic'; service_event='None'; fault_event='None'; reason=''; fault_ids=[]; fault_notes=[]; event_origin='NATURAL'; voice_interruption_ms=0.0; rrc_reestablishment_state='NOT_REQUIRED'
            access=next((x for x in active if x['type'] in {'attach_reject','rrc_setup_failure'}),None)
            if serving is None:
                best=logical[0] if logical else None
                if best and best['rsrp_dbm']>=self.min_access and not access:
                    serving=best['cell_key']; l3_event='Network Entry'; reason='Best cell above access threshold'; state='RRC_CONNECTED'; recovery_origin=float(env['distance_cumulative_m'])
                elif access and best and best['rsrp_dbm']>=self.min_access:
                    l3_event=LTE_FAULTS[access['type']]['label']; reason='Injected access failure'; fault_ids.append(access['fault_id']); fault_notes.append(access['name']); manifest.append(self._manifest(access,p,l3_event))
                else: l3_event='No Coverage'; reason='No cell above access threshold'
            else:
                source=serving; source_rsrp=cmap.get(serving,{}).get('rsrp_dbm')
                if source_rsrp is None or source_rsrp<self.min_connected:
                    coverage_bad_count += 1; radio_link_state='OUT_OF_SYNC'
                    if coverage_bad_count < self.coverage_confirm:
                        l3_event='Radio Degraded'; reason=f'Below connected threshold; confirmation {coverage_bad_count}/{self.coverage_confirm}'; state='RRC_CONNECTED_MEASUREMENT'; measurement=True
                    else:
                        candidate=next((c for c in logical if c['cell_key']!=serving and c['rsrp_dbm']>=self.reestablish_min),None)
                        if self.reestablish_enabled and candidate is not None:
                            serving=candidate['cell_key']; l3_event='RRC Reestablishment Success'; reason='Coverage degradation recovered through reestablishment'; state='RRC_CONNECTED'; measurement=False; recovery_origin=float(env['distance_cumulative_m']); radio_link_state='RECOVERED'; rrc_reestablishment_state='SUCCESS'; ho_interrupt_left=max(ho_interrupt_left,1); coverage_bad_count=0; voice_interruption_ms=max(20.0,float(self.base_latency)*2)
                        else:
                            l3_event='Coverage Lost'; reason='Confirmed radio loss and reestablishment unavailable/failed'; serving=None; state='RRC_IDLE'; measurement=False; recovery_origin=None; radio_link_state='RLF'; rrc_reestablishment_state='FAILED'; event_origin='DERIVED'; coverage_bad_count=0
                else:
                    coverage_bad_count=0; radio_link_state='IN_SYNC'
                    if measurement and source_rsrp>=self.a1: measurement=False; l3_event='A1 - Measurements Revoked'; state='RRC_CONNECTED'
                    else:
                        if not measurement and source_rsrp<=self.a2: measurement=True; l3_event='A2 - Measurements Activated'; state='RRC_CONNECTED_MEASUREMENT'
                        if measurement:
                            for c in logical:
                                if c['cell_key']!=serving and (c['rsrp_dbm']>source_rsrp+self.a3 or (c['rsrp_dbm']>=self.a4 and self.a4_action=='handover')):
                                    target=c['cell_key']; target_rsrp=c['rsrp_dbm']; break
                            if target:
                                mf=next((x for x in active if x['type'] in {'handover_failure','target_degraded','rrc_reconfiguration_failure'} and x.get('source_cell')==serving and x.get('target_cell')==target),None)
                                if mf:
                                    l3_event='Handover Failure'; fault_event=mf['name']; fault_ids.append(mf['fault_id']); fault_notes.append(mf['name']); state='RRC_CONNECTED_MEASUREMENT'; ho_interrupt_left=max(ho_interrupt_left,self.ho_interrupt)
                                    if not any(m.get('fault_id')==mf['fault_id'] for m in manifest): manifest.append(self._manifest(mf,p,'Handover blocked and source retained'))
                                else:
                                    serving=target; l3_event='Handover'; state='RRC_CONNECTED'; ho_interrupt_left=max(ho_interrupt_left,self.ho_interrupt); recovery_origin=float(env['distance_cumulative_m'])
            sc=cmap.get(serving) if serving else None; sr=sc['rsrp_dbm'] if sc else None; rf=self._rf_metrics(sc,cands)
            perf=self._performance(rf,active,l3_event,env,recovery_origin,ho_interrupt_left)
            if ho_interrupt_left>0: ho_interrupt_left-=1
            connected=serving is not None
            # Serviços começam no primeiro ponto conectado: MO VoLTE completo e FTP DL/UL simultâneos.
            if connected and volte=='IDLE':
                ims='REGISTERED'; sip='ESTABLISHED'; qci1='ACTIVE'; volte='VOLTE_ACTIVE'; voice=True; service_event='MO Call Established'; ftp_dl=ftp_ul='TRANSFERRING'
            if not connected:
                voice=False; ftp_dl=ftp_ul='PAUSED_RRC_IDLE'
            elif ftp_dl.startswith('PAUSED'):
                ftp_dl=ftp_ul='TRANSFERRING'
            # Falhas de serviço são pontuais; a janela subsequente representa somente os efeitos.
            for plan in active:
                ft=plan['type']; activation=p==int(plan['activation_point']); applied=False; result=''
                if ft in {'missing_neighbor','handover_failure','target_degraded','rrc_reconfiguration_failure','attach_reject','rrc_setup_failure'}: continue
                if ft=='volte_drop' and activation and volte=='VOLTE_ACTIVE':
                    volte='CALL_DROPPED'; sip='TERMINATED'; qci1='RELEASED'; voice=False; voice_recovery=0; voice_interruption_ms=max(1000.0,float(self.voice_recovery_points)*1000.0); service_event='VoLTE Drop'; fault_event=plan['name']; applied=True; result='Active VoLTE call dropped'
                elif ft=='volte_call_setup_failure' and activation:
                    volte='CALL_SETUP_FAILED'; sip='INVITE_FAILED'; qci1='INACTIVE'; voice=False; voice_recovery=0; voice_interruption_ms=max(1000.0,float(self.voice_recovery_points)*1000.0); service_event='VoLTE Call Setup Failure'; fault_event=plan['name']; applied=True; result='MO call setup rejected'
                elif ft=='sip_signaling_failure' and activation:
                    sip='SIGNALING_FAILED'; service_event='SIP Signaling Failure'; fault_event=plan['name']; applied=True; result='SIP transaction failed'
                elif ft in {'radio_link_failure','rrc_reestablishment_failure'} and activation and connected:
                    serving=None; state='RRC_IDLE'; l3_event='Coverage Lost'; fault_event=plan['name']; measurement=False; recovery_origin=None; applied=True; result='UE disconnected'
                elif ft=='service_request_failure' and activation and connected: service_event='Service Request Failure'; fault_event=plan['name']; applied=True; result='Data service request rejected'
                elif ft=='tau_reject' and activation and connected: service_event='TAU Reject'; fault_event=plan['name']; applied=True; result='TAU rejected'
                elif ft=='handover_ping_pong' and activation and connected: l3_event='Handover Ping-Pong'; fault_event=plan['name']; applied=True; result='Controlled A-B-A'
                elif ft=='core_ran_interaction' and activation: service_event='Core/RAN Interaction Failure'; fault_event=plan['name']; applied=True; result='S1 impairment'
                elif ft in {'low_throughput_dl','low_throughput_ul','high_latency','congestion','data_corruption_1111'}:
                    applied=True; result='Performance/data effect'; fault_event=plan['name'] if activation else fault_event
                if applied:
                    event_origin='INJECTED'; fault_ids.append(plan['fault_id']); fault_notes.append(plan['name'])
                    if not any(m.get('fault_id')==plan['fault_id'] for m in manifest): manifest.append(self._manifest(plan,p,result))
            # Sincronização obrigatória entre conectividade RRC e serviços.
            # Uma perda de cobertura/RRC encerra a chamada VoLTE ativa e pausa os FTPs;
            # ao reconectar, o fluxo MO é iniciado automaticamente e os FTPs retomam.
            connected = serving is not None
            just_lost = was_connected and not connected
            just_reconnected = (not was_connected) and connected
            if just_lost:
                if volte in {'VOLTE_ACTIVE','CALL_SETUP'}:
                    volte='CALL_DROPPED'; ims='DEREGISTERED'; sip='TERMINATED'; qci1='RELEASED'; voice=False; voice_recovery=0
                    if service_event=='None': service_event='VoLTE Drop - Coverage Loss'; event_origin='DERIVED'; voice_interruption_ms=max(1000.0,float(self.base_latency)*10)
                ftp_dl=ftp_ul='PAUSED_RRC_IDLE'
            elif not connected:
                voice=False
                if volte!='IDLE':
                    ims='DEREGISTERED'; sip='TERMINATED'; qci1='RELEASED'
                ftp_dl=ftp_ul='PAUSED_RRC_IDLE'
            elif just_reconnected:
                if ftp_dl.startswith('PAUSED'): ftp_dl=ftp_ul='TRANSFERRING'
                if volte=='CALL_DROPPED' and voice_recovery is None: voice_recovery=0
            # Processo automático MO após drop/setup failure: INVITE, TRYING, RINGING, 200 OK, ACK.
            if connected and voice_recovery is not None and service_event not in {'VoLTE Drop','VoLTE Call Setup Failure'}:
                step=voice_recovery
                seq=[('MO SIP INVITE','CALL_SETUP','REGISTERED','INVITE_SENT','INACTIVE',False),('SIP 100 Trying','CALL_SETUP','REGISTERED','TRYING','INACTIVE',False),('SIP 180 Ringing','CALL_SETUP','REGISTERED','RINGING','INACTIVE',False),('SIP 200 OK','CALL_SETUP','REGISTERED','200_OK','ACTIVE',False),('SIP ACK / VoLTE Active','VOLTE_ACTIVE','REGISTERED','ESTABLISHED','ACTIVE',True)]
                if step < len(seq):
                    service_event,volte,ims,sip,qci1,voice=seq[step]; voice_recovery += 1
                else: voice_recovery=None
            # FTP com arquivo contínuo e reinício automático após conclusão.
            now=datetime.fromisoformat(str(env['timestamp'])) if env['timestamp'] else None; dt=max((now-prev_ts).total_seconds(),0.001) if now and prev_ts else 0.0
            if now: prev_ts=now
            if connected and ftp_dl=='TRANSFERRING':
                dl_bytes += max(perf['throughput_dl_mbps'] or 0,0)*1e6/8*dt; ul_bytes += max(perf['throughput_ul_mbps'] or 0,0)*1e6/8*dt
                if dl_bytes>=self.dl_size: dl_bytes%=self.dl_size; dl_restarts+=1; service_event='FTP DL Restarted'
                if ul_bytes>=self.ul_size: ul_bytes%=self.ul_size; ul_restarts+=1; service_event='FTP UL Restarted'
            if prev_latency is None or perf['latency_ms'] is None: jitter=0.0
            else: jitter=round(abs(perf['latency_ms']-prev_latency),3)
            if perf['latency_ms'] is not None: prev_latency=perf['latency_ms']
            rtp_loss=round(min(100,(perf['packet_loss_pct'] or 0)*1.35 + (8 if not voice and volte=='CALL_DROPPED' else 0)),3) if connected else None
            rtp_jitter=round(jitter*1.2 + (20 if service_event=='VoLTE Drop' else 0),3) if connected else None
            bestn=next((c for c in logical if c['cell_key']!=serving),None); corrupted=any(x['type']=='data_corruption_1111' for x in active); observed=1111.0 if corrupted and sr is not None else sr
            susceptibility,susc_rf,susc_service,susc_load=self._susceptibility(rf,perf,rtp_loss,rtp_jitter)
            event=service_event if service_event!='None' else l3_event
            was_connected=connected
            rows.append({'radio_environment_hash':self.radio.hash,'route_point_id':p,'timestamp':env['timestamp'],'latitude':env['latitude'],'longitude':env['longitude'],'distance_from_previous_m':env['distance_from_previous_m'],'distance_cumulative_m':env['distance_cumulative_m'],'technology':'LTE','state':state,'rrc_state':state,'l3_event_type':l3_event,'service_event_type':service_event,'fault_event_type':fault_event,'event_type':event,'trigger_reason':reason,'call_status':'Connected' if connected else 'Disconnected','measurement_active':measurement,'previous_serving_cell':prev_serv,'source_cell_before_event':source,'source_rsrp_before_event_dbm':source_rsrp,'target_cell_at_decision':target,'target_rsrp_at_decision_dbm':target_rsrp,'a3_delta_db':round(target_rsrp-source_rsrp,3) if target_rsrp is not None and source_rsrp is not None else None,'a3_required_margin_db':self.a3,'serving_cell_key':serving,'serving_rsrp_true_dbm':sr,'serving_rsrp_observed_dbm':observed,'serving_earfcn':sc['earfcn'] if sc else None,'serving_pci':sc['pci'] if sc else None,'band':sc['band'] if sc else None,'serving_frequency_mhz':sc['frequency_mhz'] if sc else None,'cell_tx_power_dbm':sc['cell_tx_power_dbm'] if sc else None,'ue_tx_power_dbm':rf['ue_tx_power_dbm'],'rsrq_db':rf['rsrq_db'],'sinr_db':rf['sinr_db'],'cqi':rf['cqi'],'bler_dl_pct':rf['bler_dl_pct'],'bler_ul_pct':rf['bler_ul_pct'],'timing_advance':rf['timing_advance'],'timing_advance_distance_m':rf['timing_advance_distance_m'],'best_neighbor_cell':bestn['cell_key'] if bestn else None,'best_neighbor_rsrp_dbm':bestn['rsrp_dbm'] if bestn else None,'candidate_count_physical':len(cands),'candidate_count_logical':len(logical),'removed_missing_neighbors':','.join(sorted(x for x in removed if x)),'coverage_score':perf['coverage_score'],'coverage_quality':perf['coverage_quality'],'cell_load_pct':perf['cell_load_pct'],'prb_utilization_dl_pct':perf['prb_utilization_dl_pct'],'prb_utilization_ul_pct':perf['prb_utilization_ul_pct'],'resource_availability_pct':perf['resource_availability_pct'],'throughput_dl_mbps':perf['throughput_dl_mbps'],'throughput_ul_mbps':perf['throughput_ul_mbps'],'throughput_mbps':perf['throughput_dl_mbps'],'latency_ms':perf['latency_ms'],'jitter_ms':jitter,'packet_loss_pct':perf['packet_loss_pct'],'rtp_packet_loss_pct':rtp_loss,'rtp_jitter_ms':rtp_jitter,'handover_interruption_active':perf['handover_interruption_active'],'recovery_factor':perf['recovery_factor'],'volte_call_state':volte,'ims_registration_state':ims,'sip_dialog_state':sip,'qci1_bearer_state':qci1,'voice_service_available':voice,'ftp_dl_state':ftp_dl,'ftp_ul_state':ftp_ul,'ftp_dl_progress_bytes':round(dl_bytes,3),'ftp_ul_progress_bytes':round(ul_bytes,3),'ftp_dl_restart_count':dl_restarts,'ftp_ul_restart_count':ul_restarts,'susceptibility_score':susceptibility,'susceptibility_rf':susc_rf,'susceptibility_service':susc_service,'susceptibility_load':susc_load,'radio_link_state':radio_link_state,'rrc_reestablishment_state':rrc_reestablishment_state,'voice_interruption_ms':round(voice_interruption_ms,3),'event_origin':event_origin,'fault_id':','.join(sorted(set(fault_ids))),'fault_instance_id':','.join(sorted(set(fault_ids))),'fault_notes':','.join(sorted(set(fault_notes))),'data_quality_flag':'CORRUPTED_1111' if corrupted else 'OK'})
        return pl.DataFrame(rows,infer_schema_length=None),manifest
    def _rf_metrics(self,serving,cands):
        if not serving:return {k:None for k in ['rsrq_db','sinr_db','cqi','bler_dl_pct','bler_ul_pct','timing_advance','timing_advance_distance_m','ue_tx_power_dbm']}
        s=10**(serving['rsrp_dbm']/10); interf=sum(10**(c['rsrp_dbm']/10) for c in cands if c['cell_key']!=serving['cell_key'] and c['earfcn']==serving['earfcn']); noise_dbm=-174+10*math.log10(self.bw*1e6)+self.noise_figure; noise=10**(noise_dbm/10); sinr=10*math.log10(s/max(interf+noise,1e-30)); rssi=s+interf+noise; rsrq=10*math.log10(max(s/max(rssi,1e-30),1e-30))-3.0; cqi=int(np.digitize([sinr],CQI_THRESHOLDS)[0]); lower=(CQI_THRESHOLDS[cqi-1] if cqi>0 else -8.0); margin=sinr-lower; bler=100/(1+math.exp(1.2*(margin+1.8))); d=serving['distance_km']*1000; ta=int(np.clip(round(d/78.125),0,1282)); ue=min(self.ue_pmax,self.p0+self.alpha*serving['path_loss_db']); return {'rsrq_db':round(rsrq,3),'sinr_db':round(sinr,3),'cqi':cqi,'bler_dl_pct':round(float(np.clip(bler,0,100)),3),'bler_ul_pct':round(float(np.clip(bler*1.15+max(0,ue-20)*2,0,100)),3),'timing_advance':ta,'timing_advance_distance_m':round(ta*78.125,3),'ue_tx_power_dbm':round(ue,3)}
    def _performance(self,rf,active,event,env,recovery_origin,ho_left):
        if rf['sinr_db'] is None:return {'coverage_score':0.0,'coverage_quality':'NO_COVERAGE','cell_load_pct':None,'prb_utilization_dl_pct':None,'prb_utilization_ul_pct':None,'resource_availability_pct':None,'throughput_dl_mbps':None,'throughput_ul_mbps':None,'latency_ms':None,'packet_loss_pct':None,'handover_interruption_active':False,'recovery_factor':0.0}
        sinr=rf['sinr_db']; rsrq=rf['rsrq_db']; cqi=rf['cqi']; bler=rf['bler_dl_pct']/100; base_load=(1-self.resource)*100; severity=0
        for x in active:
            adj=x.get('support_adjustments',{}); severity=max(severity,float(adj.get('congestion_severity',0)))
            if x['type']=='congestion':
                span=max(1,x['effect_end_point']-x['effect_start_point']); progress=(env['route_point_id']-x['effect_start_point'])/span; severity=max(severity,1/(1+math.exp(-8*(progress-.5))))
        load=float(np.clip(base_load+70*severity,0,99)); avail=max(0.02,1-load/100); eff=CQI_EFF[cqi]; raw=self.bw*eff*avail*self.protocol*float(self.cfg.get('performance','mimo_factor',1.0)); dl=raw*(1-bler); ul=dl*.45*(1-rf['bler_ul_pct']/100)
        if any(x['type']=='low_throughput_dl' for x in active): dl*=.25
        if any(x['type']=='low_throughput_ul' for x in active): ul*=.2
        interrupt=ho_left>0 or event in {'Handover','Handover Failure'}
        if interrupt: dl*=.1; ul*=.1
        recovery=1.0
        if recovery_origin is not None: recovery=max(float(self.cfg.get('dynamics','recovery_min_factor',.3)),1-math.exp(-max(0,env['distance_cumulative_m']-recovery_origin)/self.recovery_dist)); dl*=recovery; ul*=recovery
        latency=self.base_latency*(1+2.5*bler)+70*severity+(80 if interrupt else 0); extra_loss=0
        for x in active:
            adj=x.get('support_adjustments',{}); latency+=float(adj.get('latency_add_ms',0)); extra_loss+=float(adj.get('packet_loss_add_pct',0))
        if any(x['type']=='high_latency' for x in active): latency+=120
        if any(x['type']=='core_ran_interaction' for x in active): latency+=80
        loss=float(np.clip(bler*8+max(0,load-80)*.35+(3 if interrupt else 0)+(5 if any(x['type']=='core_ran_interaction' for x in active) else 0)+extra_loss,0,100)); score=float(np.clip(.45*np.interp(sinr,[-10,25],[0,100])+.30*np.interp(rsrq,[-20,-5],[0,100])+.25*np.interp(cqi,[0,15],[0,100]),0,100)); quality='EXCELLENT' if score>=85 else 'GOOD' if score>=70 else 'FAIR' if score>=50 else 'POOR' if score>=30 else 'CRITICAL'
        return {'coverage_score':round(score,2),'coverage_quality':quality,'cell_load_pct':round(load,2),'prb_utilization_dl_pct':round(load,2),'prb_utilization_ul_pct':round(min(99,load*.75),2),'resource_availability_pct':round(avail*100,2),'throughput_dl_mbps':round(max(0,dl),3),'throughput_ul_mbps':round(max(0,ul),3),'latency_ms':round(latency,3),'packet_loss_pct':round(loss,3),'handover_interruption_active':interrupt,'recovery_factor':round(recovery,4)}
    @staticmethod
    def _susceptibility(rf,perf,rtp_loss=None,rtp_jitter=None):
        if rf['sinr_db'] is None:return 1.0,1.0,1.0,0.0
        rf_component=float(np.clip((100-float(perf['coverage_score']))/100,0,1))
        service_component=float(np.clip((float(rtp_loss or 0)/20)*0.7 + (float(rtp_jitter or 0)/80)*0.3,0,1))
        load_component=float(np.clip(max(0,float(perf['cell_load_pct'] or 0)-55)/45,0,1))
        raw=1.8*rf_component+1.2*service_component+0.8*load_component-1.25
        score=float(1/(1+math.exp(-raw)))
        return round(score,4),round(rf_component,4),round(service_component,4),round(load_component,4)
    @staticmethod
    def _manifest(plan,p,result):return {**plan,'point_index':p,'route_point_id':p,'result':result,'injected':True,'derived':False}

class Planner:
    def __init__(self,baseline,ran,cfg): self.b=baseline; self.ran=ran; self.cfg=cfg; self.rng=np.random.default_rng(cfg.seed+17)
    def plan(self,selected):
        out=[]; used=[]
        for ft in selected: out.append(self._one(ft,used)); used.append(out[-1]['activation_point'])
        return out
    def eligible(self,ft):
        b=self.b
        if ft in {'handover_failure','missing_neighbor','target_degraded','rrc_reconfiguration_failure'}: return b.filter((pl.col('l3_event_type')=='Handover')&pl.col('source_cell_before_event').is_not_null()&pl.col('target_cell_at_decision').is_not_null())
        if ft in {'attach_reject','rrc_setup_failure'}: return b.filter(pl.col('l3_event_type')=='Network Entry')
        if ft in {'radio_link_failure','rrc_reestablishment_failure'}: return b.filter((pl.col('call_status')=='Connected')&((pl.col('serving_rsrp_true_dbm')<-108)|(pl.col('sinr_db')<0)))
        if ft=='tau_reject': return b.filter(pl.col('l3_event_type')=='Handover')
        if ft in {'volte_drop','sip_signaling_failure'}: return b.filter((pl.col('volte_call_state')=='VOLTE_ACTIVE')&(pl.col('voice_service_available')==True)&(pl.col('call_status')=='Connected')&(pl.col('route_point_id')>=20))
        if ft=='volte_call_setup_failure': return b.filter((pl.col('call_status')=='Connected')&(pl.col('route_point_id')>=20))
        return b.filter(pl.col('call_status')=='Connected')
    def _one(self,ft,used):
        e=self.eligible(ft)
        if e.height==0: raise ValueError(f"Nenhuma oportunidade válida para {LTE_FAULTS[ft]['label']}.")
        # Pontos mais suscetíveis primeiro; evita anomalias desconectadas da física calculada.
        e=e.sort('susceptibility_score',descending=True); cand=e.to_dicts(); pool=[r for r in cand if all(abs(int(r['route_point_id'])-u)>30 for u in used)] or cand; pick_limit=min(len(pool),max(1,len(pool)//4+1)); r=pool[int(self.rng.integers(0,pick_limit))]
        p=int(r['route_point_id']); source=r.get('source_cell_before_event') or r.get('serving_cell_key'); target=r.get('target_cell_at_decision') or r.get('best_neighbor_cell')
        point_faults={'handover_failure','target_degraded','rrc_reconfiguration_failure','attach_reject','rrc_setup_failure','tau_reject','volte_drop','volte_call_setup_failure','sip_signaling_failure'}; duration=0 if ft in point_faults else 20
        score=float(r.get('susceptibility_score') or 0); adjustments={}
        if score < float(self.cfg.get('fault_planning','minimum_natural_susceptibility',0.35)):
            gap=float(self.cfg.get('fault_planning','minimum_natural_susceptibility',0.35))-score; adjustments={'packet_loss_add_pct':round(min(12,2+gap*20),3),'latency_add_ms':round(min(150,20+gap*200),3),'congestion_severity':round(min(.9,.25+gap),3),'reason':'Auxiliary impairment required because natural RF susceptibility was low'}
        fault_id=f'AUTO_{ft.upper()}'; instance_key=f"{fault_id}|{p}|{source or ''}|{target or ''}"
        return {'fault_id':fault_id,'fault_instance_id':stable_hash(instance_key)[:20],'type':ft,'name':LTE_FAULTS[ft]['label'],'family':LTE_FAULTS[ft]['family'],'activation_point':p,'effect_start_point':p,'effect_end_point':min(int(self.b['route_point_id'].max()),p+duration),'start_point':p,'end_point':min(int(self.b['route_point_id'].max()),p+duration),'source_cell':source,'target_cell':target if ft in {'handover_failure','missing_neighbor','target_degraded','rrc_reconfiguration_failure'} else None,'reason_for_selection':f"Susceptibility={score:.4f} (RF={float(r.get('susceptibility_rf') or 0):.4f}, service={float(r.get('susceptibility_service') or 0):.4f}, load={float(r.get('susceptibility_load') or 0):.4f}); baseline={r.get('l3_event_type')}/{r.get('service_event_type')}" ,'susceptibility_components':{'rf':float(r.get('susceptibility_rf') or 0),'service':float(r.get('susceptibility_service') or 0),'load':float(r.get('susceptibility_load') or 0)},'susceptibility_score':score,'support_adjustments':adjustments,'outcome':'return_to_source' if ft in {'handover_failure','rrc_reconfiguration_failure'} else 'service_state_transition'}

def validate_selection(cfg,ran):
    s=cfg.raw.get('fault_selection',{});mode=s.get('mode','specific');sel=list(s.get('selected_faults',[]))
    if any(x not in LTE_FAULTS for x in sel):raise ValueError('Falha não aderente ao LTE.')
    if mode=='specific' and len(sel)!=1:raise ValueError('Falha específica exige uma opção.')
    if mode=='combo' and len(sel)<2:raise ValueError('Combo exige ao menos duas falhas.')
    if 'tau_reject' in sel and 'tac' not in ran.columns:raise ValueError('TAU Reject exige TAC.')
    return sel

def metrics(df):
    return {
        'rows':df.height,
        'handovers':df.filter(pl.col('l3_event_type')=='Handover').height,
        'handover_failures':df.filter(pl.col('l3_event_type')=='Handover Failure').height,
        'coverage_lost_events':df.filter(pl.col('l3_event_type')=='Coverage Lost').height,
        'disconnected_points':df.filter(pl.col('call_status')=='Disconnected').height,
        'fault_affected_points':df.filter(pl.col('fault_id')!='').height,
        'volte_drops':df.filter(pl.col('service_event_type')=='VoLTE Drop').height,
        'natural_volte_drops':df.filter(pl.col('service_event_type')=='VoLTE Drop - Coverage Loss').height,
        'volte_active_points':df.filter(pl.col('volte_call_state')=='VOLTE_ACTIVE').height,
        'voice_active_while_disconnected':df.filter((pl.col('call_status')=='Disconnected') & ((pl.col('volte_call_state')=='VOLTE_ACTIVE') | (pl.col('voice_service_available')==True))).height,
        'ftp_transferring_while_disconnected':df.filter((pl.col('call_status')=='Disconnected') & ((pl.col('ftp_dl_state')=='TRANSFERRING') | (pl.col('ftp_ul_state')=='TRANSFERRING'))).height,
        'ftp_dl_restarts':int(df['ftp_dl_restart_count'].max() or 0),
        'ftp_ul_restarts':int(df['ftp_ul_restart_count'].max() or 0),
        'mean_dl_mbps':round(df['throughput_dl_mbps'].drop_nulls().mean() or 0,3),
        'mean_latency_ms':round(df['latency_ms'].drop_nulls().mean() or 0,3),
        'mean_packet_loss_pct':round(df['packet_loss_pct'].drop_nulls().mean() or 0,3),
        'mean_rtp_packet_loss_pct':round(df['rtp_packet_loss_pct'].drop_nulls().mean() or 0,3),
        'mean_rtp_jitter_ms':round(df['rtp_jitter_ms'].drop_nulls().mean() or 0,3),
        'voice_interruption_total_ms':round(df['voice_interruption_ms'].drop_nulls().sum() or 0,3),
        'rrc_reestablishment_successes':df.filter(pl.col('rrc_reestablishment_state')=='SUCCESS').height,
        'rrc_reestablishment_failures':df.filter(pl.col('rrc_reestablishment_state')=='FAILED').height,
        'ftp_dl_total_bytes':round(float(df['ftp_dl_progress_bytes'][-1] or 0),3),
        'ftp_ul_total_bytes':round(float(df['ftp_ul_progress_bytes'][-1] or 0),3),
    }


def _write_json(path:Path,obj:Any):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')


def _build_artifact_manifest(folder:Path,run_id:str)->dict:
    excluded={'artifact_manifest.json','SUCCESS.marker','FAILED.marker'}
    files={}
    for path in sorted(folder.iterdir()):
        if path.is_file() and path.name not in excluded and not path.name.endswith('.zip'):
            files[path.name]={'sha256':sha256_file(path),'size_bytes':path.stat().st_size}
    return {**_artifact_header(run_id),'created_at':datetime.now().isoformat(),'files':files}


def _validate_manifest_files(folder:Path,manifest:dict)->list[str]:
    errors=[]
    for name,meta in manifest.get('files',{}).items():
        path=folder/name
        if not path.exists(): errors.append(f'Artefato ausente: {name}')
        elif sha256_file(path)!=meta.get('sha256'): errors.append(f'Hash divergente: {name}')
        elif path.stat().st_size!=int(meta.get('size_bytes',-1)): errors.append(f'Tamanho divergente: {name}')
    return errors


def _create_result_zip(final:Path)->Path:
    zip_path=final.parent/f'{final.name}.zip'
    if zip_path.exists(): zip_path.unlink()
    with zipfile.ZipFile(zip_path,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for path in sorted(final.rglob('*')):
            if path.is_file(): z.write(path,path.relative_to(final.parent))
    return zip_path


def _artifact_header(run_id:str):
    return {'run_id':run_id,'simulator_version':SIMULATOR_VERSION,'engine_id':ENGINE_ID,'schema_version':SCHEMA_VERSION}


def _validate_timestamp(df:pl.DataFrame,mode:str,errors:list[str]):
    if mode=='none':
        return
    if 'timestamp' not in df.columns:
        errors.append('Coluna timestamp ausente.')
        return
    values=df['timestamp'].to_list()
    if any(v in (None,'') for v in values):
        errors.append(f'Timestamp possui valores nulos no modo {mode}.')
        return
    try:
        parsed=[datetime.fromisoformat(str(v)) for v in values]
    except Exception:
        errors.append('Timestamp não está em ISO 8601 válido.')
        return
    non_increasing=sum(parsed[i] <= parsed[i-1] for i in range(1,len(parsed)))
    if non_increasing:
        errors.append(f'Timestamp não é estritamente crescente ({non_increasing} transições inválidas).')


def validate_integrity(b,s,plans,manifest,comparison,rh,run_id,timestamp_mode):
    errors=[]
    required_missing_b=sorted(REQUIRED_GROUND_TRUTH_COLUMNS-set(b.columns))
    required_missing_s=sorted(REQUIRED_GROUND_TRUTH_COLUMNS-set(s.columns))
    if required_missing_b: errors.append(f'Schema baseline incompleto: {required_missing_b}')
    if required_missing_s: errors.append(f'Schema cenário incompleto: {required_missing_s}')
    if b.height!=s.height or b['route_point_id'].to_list()!=s['route_point_id'].to_list():
        errors.append('Baseline/cenário divergentes em pontos.')
    for name,df in [('baseline',b),('scenario',s)]:
        for col,expected in [('run_id',run_id),('simulator_version',SIMULATOR_VERSION),('engine_id',ENGINE_ID),('schema_version',SCHEMA_VERSION)]:
            if col not in df.columns or df[col].n_unique()!=1 or df[col][0]!=expected:
                errors.append(f'{name}: {col} inconsistente.')
        if 'radio_environment_hash' not in df.columns or df['radio_environment_hash'].n_unique()!=1 or df['radio_environment_hash'][0]!=rh:
            errors.append(f'{name}: ambiente RF divergente.')
    _validate_timestamp(b,timestamp_mode,errors)
    _validate_timestamp(s,timestamp_mode,errors)
    planned={p['fault_instance_id'] for p in plans}
    manifested={m.get('fault_instance_id') for m in manifest}
    observed=set()
    if 'fault_instance_id' in s.columns:
        for value in s['fault_instance_id'].to_list():
            if value:
                observed.update(x for x in str(value).split(',') if x)
    if planned!=manifested:
        errors.append(f'Plano e manifesto divergem: planned={sorted(planned)}, manifested={sorted(manifested)}')
    if not planned.issubset(observed):
        errors.append(f'Falhas planejadas sem efeito observado: {sorted(planned-observed)}')
    if comparison['baseline']!=metrics(b) or comparison['fault_scenario']!=metrics(s):
        errors.append('Comparação não corresponde aos Parquets.')
    semantic_errors=[]
    for label,df in [('baseline',b),('scenario',s)]:
        invalid_voice=df.filter((pl.col('call_status')=='Disconnected') & ((pl.col('volte_call_state')=='VOLTE_ACTIVE') | (pl.col('voice_service_available')==True) | (pl.col('qci1_bearer_state')=='ACTIVE') | (pl.col('sip_dialog_state')=='ESTABLISHED')))
        if invalid_voice.height:
            semantic_errors.append(f'{label}: serviço VoLTE ativo durante {invalid_voice.height} ponto(s) desconectado(s).')
        invalid_ftp=df.filter((pl.col('call_status')=='Disconnected') & ((pl.col('ftp_dl_state')=='TRANSFERRING') | (pl.col('ftp_ul_state')=='TRANSFERRING')))
        if invalid_ftp.height:
            semantic_errors.append(f'{label}: FTP transferindo durante {invalid_ftp.height} ponto(s) desconectado(s).')
        loss_rows=df.filter(pl.col('l3_event_type')=='Coverage Lost')
        if loss_rows.height:
            bad_loss=loss_rows.filter(~pl.col('service_event_type').is_in(['VoLTE Drop - Coverage Loss','None']))
            if bad_loss.height:
                semantic_errors.append(f'{label}: transição de perda de cobertura com estado de serviço inconsistente.')
    for plan in plans:
        fid=plan['fault_id']; ft=plan['type']; activation=int(plan['activation_point']); row=s.filter(pl.col('route_point_id')==activation)
        if row.height!=1: semantic_errors.append(f'{fid}: ponto de ativação ausente.')
        elif ft=='volte_drop':
            before=s.filter(pl.col('route_point_id')==activation-1)
            if before.height and before['volte_call_state'][0] != 'VOLTE_ACTIVE': semantic_errors.append(f'{fid}: VoLTE não estava ativa antes do drop.')
            if row['service_event_type'][0] != 'VoLTE Drop' or row['volte_call_state'][0] != 'CALL_DROPPED': semantic_errors.append(f'{fid}: transição semântica de drop inválida.')
            injected_drop=s.filter((pl.col('service_event_type')=='VoLTE Drop') & pl.col('fault_id').str.contains(fid, literal=True))
            if injected_drop.height != 1: semantic_errors.append(f'{fid}: VoLTE Drop injetado deve ocorrer em exatamente um ponto.')
        if row.height and fid not in str(row['fault_id'][0]): semantic_errors.append(f'{fid}: fault_id ausente no ponto de ativação.')
    errors.extend(semantic_errors)
    return {
        'status':'PASSED' if not errors else 'FAILED_OUTPUT_INTEGRITY',
        'same_engine':not any('engine_id' in x for x in errors),
        'same_radio_environment':not any('ambiente RF' in x for x in errors),
        'same_route_points':not any('pontos' in x for x in errors),
        'all_planned_faults_observed':not any('Falhas planejadas' in x or 'Plano e manifesto' in x for x in errors),
        'comparison_matches_saved_outputs':not any('Comparação' in x for x in errors),
        'schema_valid':not any('Schema' in x for x in errors),
        'timestamp_valid':not any('Timestamp' in x for x in errors),
        'semantic_integrity':not bool(semantic_errors),
        'errors':errors,
    }


def _make_run_id(seed:int)->str:
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    return f'run_{stamp}_{seed}_{uuid.uuid4().hex[:8]}'


def _attach_metadata(df:pl.DataFrame,run_id:str)->pl.DataFrame:
    return df.with_columns(
        pl.lit(run_id).alias('run_id'),
        pl.lit(SIMULATOR_VERSION).alias('simulator_version'),
        pl.lit(ENGINE_ID).alias('engine_id'),
        pl.lit(SCHEMA_VERSION).alias('schema_version'),
    )


def _validate_artifact_headers(docs:list[dict],run_id:str,errors:list[str]):
    for i,doc in enumerate(docs):
        for k,v in _artifact_header(run_id).items():
            if doc.get(k)!=v:
                errors.append(f'Artefato JSON/YAML {i} com {k} inconsistente.')


def run(args):
    t=time.perf_counter()
    cfg_path=Path(args.config)
    cfg=SimCfg(yaml.safe_load(cfg_path.read_text(encoding='utf-8')) or {})
    route=prepare_route(Path(args.route),cfg,args.route_sheet,args.geojson_spacing_m)
    ran=prepare_ran(Path(args.ran),args.ran_sheet)
    selected=validate_selection(cfg,ran)
    output_root=Path(args.out_dir)
    output_root.mkdir(parents=True,exist_ok=True)
    run_id=_make_run_id(cfg.seed)
    staging=output_root/f'.{run_id}.staging'
    final=output_root/run_id
    failed=output_root/f'{run_id}.FAILED'
    if staging.exists(): shutil.rmtree(staging)
    staging.mkdir(parents=True)
    try:
        print(f'[RUN_ID] {run_id}',flush=True)
        print('[1/7] Entradas, tempo e configuração validados',flush=True)
        radio=RadioEnvironment(route,ran,cfg)
        print('[2/7] Ambiente RF e métricas físicas calculados',flush=True)
        machine=StateMachine(radio,cfg)
        baseline,_=machine.simulate([])
        baseline=_attach_metadata(baseline,run_id)
        print('[3/7] Baseline executado no motor unificado',flush=True)
        plans=Planner(baseline,ran,cfg).plan(selected)
        for plan in plans:
            plan.update(_artifact_header(run_id))
        print('[4/7] Plano automático criado',flush=True)
        scenario,manifest=machine.simulate(plans)
        instance_by_fault={p['fault_id']:p['fault_instance_id'] for p in plans}
        scenario=scenario.with_columns(pl.col('fault_id').map_elements(lambda value: ','.join(instance_by_fault.get(x,x) for x in str(value).split(',') if x) if value else '', return_dtype=pl.String).alias('fault_instance_id'))
        scenario=_attach_metadata(scenario,run_id)
        for item in manifest:
            item.update(_artifact_header(run_id))
        print('[5/7] Cenário executado com métricas RF/IP',flush=True)

        bp=staging/'baseline_ground_truth.parquet'
        sp=staging/'simulation_ground_truth.parquet'
        csvp=staging/'simulated_drive_test.csv'
        baseline.write_parquet(bp)
        scenario.write_parquet(sp)
        missing_observed=[c for c in OBSERVED_DRIVE_TEST_COLUMNS if c not in scenario.columns]
        if missing_observed:
            raise RuntimeError(f'Schema observado incompleto: {missing_observed}')
        scenario.select(OBSERVED_DRIVE_TEST_COLUMNS).write_csv(csvp,separator=';')

        header=_artifact_header(run_id)
        plan_doc={**header,'selection_mode':cfg.raw.get('fault_selection',{}).get('mode','specific'),'requested_faults':selected,'radio_environment_hash':radio.hash,'planned_instances':plans}
        manifest_doc={**header,'records':manifest}
        _write_json(staging/'fault_plan.json',plan_doc)
        _write_json(staging/'fault_manifest.json',manifest_doc)

        executed={**header,'configuration':cfg.raw,'planned_faults':plans}
        (staging/'simulation_config_executed.yaml').write_text(yaml.safe_dump(executed,sort_keys=False,allow_unicode=True),encoding='utf-8')
        gui_cfg={**header,'configuration':cfg.raw}
        (staging/'simulation_config_gui.yaml').write_text(yaml.safe_dump(gui_cfg,sort_keys=False,allow_unicode=True),encoding='utf-8')

        sb=pl.read_parquet(bp)
        ss=pl.read_parquet(sp)
        comparison={**header,'baseline':metrics(sb),'fault_scenario':metrics(ss),'planned_faults':len(plans),'manifest_records':len(manifest)}
        integrity=validate_integrity(sb,ss,plans,manifest,comparison,radio.hash,run_id,str(cfg.get('mobility','timestamp_mode','source')))
        comparison['integrity_status']=integrity['status']
        _write_json(staging/'scenario_comparison.json',comparison)

        summary={
            **header,
            'gui_schema_version':GUI_SCHEMA_VERSION,
            'engine_id_baseline':ENGINE_ID,
            'engine_id_scenario':ENGINE_ID,
            'seed':cfg.seed,
            'route_points':route.height,
            'ran_cells':ran.height,
            'selected_faults':selected,
            'planned_faults':len(plans),
            'timestamp_mode':cfg.get('mobility','timestamp_mode','source'),
            'minimum_timestamp_step_ms':cfg.get('mobility','minimum_timestamp_step_ms',1.0),
            'zero_distance_transitions':int((route['distance_from_previous_m'] == 0).sum()) - 1,
            'ground_truth_column_count':len(ss.columns),
            'required_columns_present':not bool(REQUIRED_GROUND_TRUTH_COLUMNS-set(ss.columns)),
            'observed_drive_test_column_count':len(OBSERVED_DRIVE_TEST_COLUMNS),
            'runtime_seconds':round(time.perf_counter()-t,3),
            'route_sha256':sha256_file(Path(args.route)),
            'ran_sha256':sha256_file(Path(args.ran)),
            'config_sha256':sha256_file(cfg_path),
            'radio_environment_hash':radio.hash,
            'baseline_sha256':sha256_file(bp),
            'scenario_sha256':sha256_file(sp),
            'observed_drive_test_sha256':sha256_file(csvp),
            'fault_plan_hash':sha256_file(staging/'fault_plan.json'),
            'manifest_hash':sha256_file(staging/'fault_manifest.json'),
            'comparison_integrity':integrity,
        }
        _write_json(staging/'simulation_summary.json',summary)
        print('[6/7] Saídas gravadas e relidas',flush=True)

        # Segunda leitura de todos os artefatos e validação cruzada final.
        summary_r=json.loads((staging/'simulation_summary.json').read_text(encoding='utf-8'))
        plan_r=json.loads((staging/'fault_plan.json').read_text(encoding='utf-8'))
        manifest_r=json.loads((staging/'fault_manifest.json').read_text(encoding='utf-8'))
        comparison_r=json.loads((staging/'scenario_comparison.json').read_text(encoding='utf-8'))
        cross_errors=[]
        _validate_artifact_headers([summary_r,plan_r,manifest_r,comparison_r],run_id,cross_errors)
        if comparison_r['baseline']!=metrics(pl.read_parquet(bp)) or comparison_r['fault_scenario']!=metrics(pl.read_parquet(sp)):
            cross_errors.append('Comparação relida diverge dos Parquets finais.')
        if summary_r['baseline_sha256']!=sha256_file(bp) or summary_r['scenario_sha256']!=sha256_file(sp):
            cross_errors.append('Hashes finais dos Parquets divergentes.')
        if integrity['status']!='PASSED' or cross_errors:
            all_errors=integrity['errors']+cross_errors
            raise RuntimeError('FAILED_OUTPUT_INTEGRITY: '+' | '.join(all_errors))

        artifact_manifest=_build_artifact_manifest(staging,run_id)
        _write_json(staging/'artifact_manifest.json',artifact_manifest)
        manifest_errors=_validate_manifest_files(staging,artifact_manifest)
        if manifest_errors:
            raise RuntimeError('FAILED_ARTIFACT_MANIFEST: '+' | '.join(manifest_errors))
        success={**header,'status':'PASSED','summary_sha256':sha256_file(staging/'simulation_summary.json'),'artifact_manifest_sha256':sha256_file(staging/'artifact_manifest.json'),'validated_file_count':len(artifact_manifest['files'])}
        _write_json(staging/'SUCCESS.marker',success)
        os.replace(staging,final)
        package=_create_result_zip(final)
        print(f'[OUTPUT_DIR] {final}',flush=True)
        print(f'[RESULT_PACKAGE] {package}',flush=True)
        print('[7/7] Integridade validada — simulação concluída',flush=True)
        return 0
    except Exception as exc:
        try:
            if staging.exists():
                (staging/'FAILED.marker').write_text(json.dumps({**_artifact_header(run_id),'status':'FAILED_OUTPUT_INTEGRITY','error':str(exc)},ensure_ascii=False,indent=2),encoding='utf-8')
                if failed.exists(): shutil.rmtree(failed)
                os.replace(staging,failed)
        finally:
            raise

def main():
    p=argparse.ArgumentParser();p.add_argument('--route',required=True);p.add_argument('--ran',required=True);p.add_argument('--config',required=True);p.add_argument('--out-dir',default='simulation_output',help='Diretório raiz; cada execução cria uma subpasta run_* exclusiva.');p.add_argument('--route-sheet');p.add_argument('--ran-sheet');p.add_argument('--geojson-spacing-m',type=float,default=10);return run(p.parse_args())
if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception as e:print(f'[ERRO] {e}',file=sys.stderr);raise
