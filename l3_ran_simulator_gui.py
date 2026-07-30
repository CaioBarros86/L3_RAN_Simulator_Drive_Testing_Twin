from __future__ import annotations
import queue, subprocess, sys, threading, uuid
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox
import customtkinter as ctk
import yaml
from fault_catalog import LTE_FAULTS

ctk.set_appearance_mode('dark'); ctk.set_default_color_theme('blue')

class App(ctk.CTk):
    def __init__(self):
        super().__init__(); self.title('L3 RAN Simulator v1.8 — Validated Plausibility'); self.geometry('1240x860'); self.minsize(1080,740); self.q=queue.Queue(); self.proc=None
        self.route=tk.StringVar();self.ran=tk.StringVar();self.out=tk.StringVar(value=str(Path.cwd()/'simulation_output'));self.route_sheet=tk.StringVar();self.ran_sheet=tk.StringVar();self.spacing=tk.StringVar(value='10');self.seed=tk.StringVar(value='20260619')
        self.timestamp_mode=tk.StringVar(value='speed_based');self.start_datetime=tk.StringVar(value='2026-01-15T12:00:00+00:00');self.speed=tk.StringVar(value='40');self.interval=tk.StringVar(value='1.0');self.min_timestamp_step=tk.StringVar(value='1.0')
        self.model=tk.StringVar(value='cost231_hata');self.environment=tk.StringVar(value='urban');self.shadow_sigma=tk.StringVar(value='4.0');self.shadow_corr=tk.StringVar(value='50.0');self.radius_km=tk.StringVar(value='30');self.top_k=tk.StringVar(value='16');self.hpbw=tk.StringVar(value='65');self.fbr=tk.StringVar(value='25')
        self.a1=tk.StringVar(value='-95');self.a2=tk.StringVar(value='-100');self.a3=tk.StringVar(value='3');self.a4=tk.StringVar(value='-96');self.a4_action=tk.StringVar(value='handover');self.min_access=tk.StringVar(value='-116');self.min_connected=tk.StringVar(value='-120');self.coverage_confirm=tk.StringVar(value='2');self.reestablish_min=tk.StringVar(value='-112')
        self.bandwidth=tk.StringVar(value='20');self.resource=tk.StringVar(value='0.75');self.protocol=tk.StringVar(value='0.75');self.base_latency=tk.StringVar(value='25');self.mimo=tk.StringVar(value='1.0');self.noise_figure=tk.StringVar(value='7');self.ue_pmax=tk.StringVar(value='23');self.ue_p0=tk.StringVar(value='-80');self.ue_alpha=tk.StringVar(value='0.8');self.ho_interrupt=tk.StringVar(value='1');self.recovery_distance=tk.StringVar(value='50');self.recovery_min=tk.StringVar(value='0.30');self.ftp_dl_size=tk.StringVar(value='100');self.ftp_ul_size=tk.StringVar(value='1');self.volte_recovery=tk.StringVar(value='6');self.min_susceptibility=tk.StringVar(value='0.35')
        self.mode=tk.StringVar(value='specific');self.fault_vars={k: tk.BooleanVar(master=self, value=False) for k in LTE_FAULTS};self.status=tk.StringVar(value='Pronto')
        self._build();self.after(100,self._drain)
    def _build(self):
        self.grid_columnconfigure(0,weight=1);self.grid_rowconfigure(1,weight=1);ctk.CTkLabel(self,text='L3 RAN Simulator — Drive Testing Twin',font=ctk.CTkFont(size=25,weight='bold')).grid(row=0,column=0,padx=22,pady=(16,10),sticky='w')
        tabs=ctk.CTkTabview(self);tabs.grid(row=1,column=0,padx=18,pady=(0,18),sticky='nsew')
        ti=tabs.add('Entradas e Tempo');tp=tabs.add('Propagação');tl=tabs.add('Eventos L3');td=tabs.add('Desempenho');tf=tabs.add('Falhas LTE');tr=tabs.add('Validação e Execução')
        for tab in [ti,tp,tl,td,tf,tr]:tab.grid_columnconfigure(1,weight=1)
        self._path(ti,0,'Arquivo da rota',self.route,self._pick_route);self._path(ti,1,'Base física RAN',self.ran,self._pick_ran);self._path(ti,2,'Diretório de saída',self.out,self._pick_out);self._entry(ti,3,'Aba da rota (Excel)',self.route_sheet);self._entry(ti,4,'Aba da RAN (Excel)',self.ran_sheet);self._entry(ti,5,'Espaçamento GeoJSON (m)',self.spacing);self._entry(ti,6,'Seed',self.seed);self._option(ti,7,'Modo de timestamp',self.timestamp_mode,['source','speed_based','fixed_interval','none']);self._entry(ti,8,'Data/hora inicial ISO',self.start_datetime);self._entry(ti,9,'Velocidade média (km/h)',self.speed);self._entry(ti,10,'Intervalo fixo (s)',self.interval);self._entry(ti,11,'Passo temporal mínimo (ms)',self.min_timestamp_step)
        self._option(tp,0,'Modelo RF',self.model,['cost231_hata','3gpp_uma']);self._option(tp,1,'Ambiente',self.environment,['urban','suburban','rural']);self._entry(tp,2,'Shadow fading sigma (dB)',self.shadow_sigma);self._entry(tp,3,'Distância de descorrelação (m)',self.shadow_corr);self._entry(tp,4,'Raio de candidatas (km)',self.radius_km);self._entry(tp,5,'Top-K de candidatas',self.top_k);self._entry(tp,6,'HPBW horizontal (graus)',self.hpbw);self._entry(tp,7,'Front-to-back ratio (dB)',self.fbr);self._entry(tp,8,'Noise Figure (dB)',self.noise_figure);self._entry(tp,9,'UE Pmax (dBm)',self.ue_pmax);self._entry(tp,10,'UE Power P0 (dBm)',self.ue_p0);self._entry(tp,11,'UE Power alpha',self.ue_alpha)
        self._entry(tl,0,'A1 threshold (dBm)',self.a1);self._entry(tl,1,'A2 threshold (dBm)',self.a2);self._entry(tl,2,'A3 margin (dB)',self.a3);self._entry(tl,3,'A4 threshold (dBm)',self.a4);self._option(tl,4,'Ação A4',self.a4_action,['handover','measurement_only']);self._entry(tl,5,'RSRP mínimo de acesso (dBm)',self.min_access);self._entry(tl,6,'RSRP mínimo conectado (dBm)',self.min_connected);self._entry(tl,7,'Confirmação de perda de cobertura (pontos)',self.coverage_confirm);self._entry(tl,8,'RSRP mínimo para RRC Reestablishment (dBm)',self.reestablish_min);ctk.CTkLabel(tl,text='A2 ativa medições; A3/A4 dependem de A2; A1 revoga. Perda de cobertura exige confirmação e tenta RRC Reestablishment antes da desconexão.',wraplength=850,justify='left').grid(row=9,column=0,columnspan=3,padx=15,pady=18,sticky='w')
        self._entry(td,0,'Largura de banda (MHz)',self.bandwidth);self._entry(td,1,'Disponibilidade de recursos (0–1)',self.resource);self._entry(td,2,'Eficiência de protocolo (0–1)',self.protocol);self._entry(td,3,'Latência base (ms)',self.base_latency);self._entry(td,4,'Fator MIMO',self.mimo);self._entry(td,5,'Interrupção de HO (pontos)',self.ho_interrupt);self._entry(td,6,'Distância de recuperação (m)',self.recovery_distance);self._entry(td,7,'Fator mínimo de recuperação',self.recovery_min);self._entry(td,8,'Arquivo FTP DL (GB)',self.ftp_dl_size);self._entry(td,9,'Arquivo FTP UL (GB)',self.ftp_ul_size);self._entry(td,10,'Recuperação VoLTE MO (pontos)',self.volte_recovery);self._entry(td,11,'Susceptibilidade mínima natural',self.min_susceptibility);ctk.CTkLabel(td,text='Saídas adicionais: RSRQ, SINR, CQI, BLER DL/UL, TA, Tx Power, carga, throughput DL/UL, jitter, packet loss, interrupção e recuperação.',wraplength=1080,justify='left',anchor='w').grid(row=12,column=0,columnspan=2,padx=15,pady=(18,8),sticky='ew')
        ctk.CTkLabel(tf,text='Escolha somente uma falha ou um combo. O AutoPlanner decide local, células, duração e efeito.',font=ctk.CTkFont(size=15,weight='bold')).grid(row=0,column=0,columnspan=3,padx=15,pady=12,sticky='w');ctk.CTkRadioButton(tf,text='Falha específica',variable=self.mode,value='specific',command=self._mode_changed).grid(row=1,column=0,padx=15,pady=6,sticky='w');ctk.CTkRadioButton(tf,text='Combo (mínimo 2)',variable=self.mode,value='combo',command=self._mode_changed).grid(row=1,column=1,padx=15,pady=6,sticky='w');box=ctk.CTkScrollableFrame(tf);box.grid(row=2,column=0,columnspan=3,padx=12,pady=10,sticky='nsew');tf.grid_rowconfigure(2,weight=1);families={}
        for k,m in LTE_FAULTS.items():families.setdefault(m['family'],[]).append((k,m['label']))
        r=0
        for fam,items in families.items():
            ctk.CTkLabel(box,text=fam.upper(),font=ctk.CTkFont(weight='bold')).grid(row=r,column=0,padx=8,pady=(10,4),sticky='w');r+=1
            for k,label in items:ctk.CTkCheckBox(box,text=label,variable=self.fault_vars[k],command=lambda x=k:self._select_fault(x)).grid(row=r,column=0,padx=22,pady=4,sticky='w');r+=1
        self.count=ctk.CTkLabel(tf,text='0 selecionadas');self.count.grid(row=3,column=0,padx=15,pady=8,sticky='w')
        buttons=ctk.CTkFrame(tr,fg_color='transparent');buttons.grid(row=0,column=0,columnspan=2,padx=12,pady=12,sticky='ew');buttons.grid_columnconfigure((0,1),weight=1);ctk.CTkButton(buttons,text='1. Pré-analisar',command=self.validate_only,height=42).grid(row=0,column=0,padx=(0,6),sticky='ew');ctk.CTkButton(buttons,text='2. Validar e simular',command=self.simulate,height=42).grid(row=0,column=1,padx=(6,0),sticky='ew');self.progress=ctk.CTkProgressBar(tr);self.progress.grid(row=1,column=0,columnspan=2,padx=12,pady=8,sticky='ew');self.progress.set(0);ctk.CTkLabel(tr,textvariable=self.status).grid(row=2,column=0,columnspan=2,padx=12,pady=5,sticky='w');self.log=ctk.CTkTextbox(tr);self.log.grid(row=3,column=0,columnspan=2,padx=12,pady=12,sticky='nsew');tr.grid_rowconfigure(3,weight=1)
    def _path(self,p,r,l,v,c):ctk.CTkLabel(p,text=l).grid(row=r,column=0,padx=15,pady=8,sticky='w');ctk.CTkEntry(p,textvariable=v).grid(row=r,column=1,padx=10,pady=8,sticky='ew');ctk.CTkButton(p,text='Selecionar',command=c,width=110).grid(row=r,column=2,padx=15,pady=8)
    def _entry(self,p,r,l,v):ctk.CTkLabel(p,text=l).grid(row=r,column=0,padx=15,pady=8,sticky='w');ctk.CTkEntry(p,textvariable=v).grid(row=r,column=1,padx=10,pady=8,sticky='ew')
    def _option(self,p,r,l,v,vals):ctk.CTkLabel(p,text=l).grid(row=r,column=0,padx=15,pady=8,sticky='w');ctk.CTkOptionMenu(p,variable=v,values=vals).grid(row=r,column=1,padx=10,pady=8,sticky='ew')
    def _pick_route(self):
        x=filedialog.askopenfilename(filetypes=[('Rotas','*.geojson *.json *.csv *.parquet *.xlsx *.xlsm'),('Todos','*.*')]);self.route.set(x or self.route.get())
    def _pick_ran(self):
        x=filedialog.askopenfilename(filetypes=[('RAN','*.csv *.parquet *.xlsx *.xlsm'),('Todos','*.*')]);self.ran.set(x or self.ran.get())
    def _pick_out(self):
        x=filedialog.askdirectory();self.out.set(x or self.out.get())
    def _select_fault(self,k):
        if self.mode.get()=='specific' and self.fault_vars[k].get():
            for x,v in self.fault_vars.items():
                if x!=k:v.set(False)
        self._update_count()
    def _mode_changed(self):
        if self.mode.get()=='specific':
            sel=[k for k,v in self.fault_vars.items() if v.get()]
            for k in sel[1:]:self.fault_vars[k].set(False)
        self._update_count()
    def _update_count(self):
        n=sum(v.get() for v in self.fault_vars.values());self.count.configure(text=f'{n} selecionadas — mínimo: {1 if self.mode.get()=="specific" else 2}')
    def _num(self,v,name,integer=False):
        try:return int(v.get()) if integer else float(v.get())
        except:raise ValueError(f'Valor inválido em {name}.')
    def _selected(self):return [k for k,v in self.fault_vars.items() if v.get()]
    def _validate(self):
        if not self.route.get() or not Path(self.route.get()).exists():raise ValueError('Selecione uma rota válida.')
        if not self.ran.get() or not Path(self.ran.get()).exists():raise ValueError('Selecione uma base RAN válida.')
        s=self._selected()
        if self.mode.get()=='specific' and len(s)!=1:raise ValueError('Falha específica exige exatamente uma seleção.')
        if self.mode.get()=='combo' and len(s)<2:raise ValueError('Combo exige pelo menos duas falhas.')
        if self._num(self.a1,'A1')<=self._num(self.a2,'A2'):raise ValueError('A1 deve ser superior a A2.')
        for v,n in [(self.resource,'recursos'),(self.protocol,'eficiência'),(self.ue_alpha,'alpha'),(self.recovery_min,'recuperação mínima')]:
            x=self._num(v,n)
            if not 0<x<=1:raise ValueError(f'{n} deve estar em (0,1].')
        if self._num(self.top_k,'Top-K',True)<2:raise ValueError('Top-K deve ser pelo menos 2.')
        if self.timestamp_mode.get() in {'speed_based','fixed_interval'}:
            try:__import__('datetime').datetime.fromisoformat(self.start_datetime.get())
            except:raise ValueError('Data/hora inicial deve estar em ISO 8601.')
        return s
    def _config(self):
        s=self._validate();return {'simulation':{'random_seed':self._num(self.seed,'seed',True)},'mobility':{'timestamp_mode':self.timestamp_mode.get(),'start_datetime':self.start_datetime.get(),'average_speed_kmh':self._num(self.speed,'velocidade'),'sample_interval_seconds':self._num(self.interval,'intervalo'),'minimum_timestamp_step_ms':self._num(self.min_timestamp_step,'passo temporal mínimo')},'propagation':{'model':self.model.get(),'environment':self.environment.get(),'shadow_sigma_db':self._num(self.shadow_sigma,'shadow'),'shadow_correlation_distance_m':self._num(self.shadow_corr,'correlação')},'candidate_selection':{'radius_km':self._num(self.radius_km,'raio'),'top_k':self._num(self.top_k,'Top-K',True)},'antenna':{'horizontal_beamwidth_deg':self._num(self.hpbw,'HPBW'),'front_to_back_ratio_db':self._num(self.fbr,'FBR')},'events':{'a1_threshold_dbm':self._num(self.a1,'A1'),'a2_threshold_dbm':self._num(self.a2,'A2'),'a3_margin_db':self._num(self.a3,'A3'),'a4_threshold_dbm':self._num(self.a4,'A4'),'a4_action':self.a4_action.get(),'minimum_access_rsrp_dbm':self._num(self.min_access,'mínimo acesso'),'minimum_connected_rsrp_dbm':self._num(self.min_connected,'mínimo conectado'),'coverage_loss_confirmation_points':self._num(self.coverage_confirm,'confirmação de cobertura',True),'rrc_reestablishment_min_rsrp_dbm':self._num(self.reestablish_min,'RSRP de reestablishment'),'rrc_reestablishment_enabled':True},'radio_metrics':{'noise_figure_db':self._num(self.noise_figure,'noise figure'),'ue_pmax_dbm':self._num(self.ue_pmax,'UE Pmax'),'ue_power_p0_dbm':self._num(self.ue_p0,'UE P0'),'ue_power_alpha':self._num(self.ue_alpha,'UE alpha')},'performance':{'bandwidth_mhz':self._num(self.bandwidth,'banda'),'resource_availability':self._num(self.resource,'recursos'),'protocol_efficiency':self._num(self.protocol,'eficiência'),'base_latency_ms':self._num(self.base_latency,'latência'),'mimo_factor':self._num(self.mimo,'MIMO')},'dynamics':{'handover_interruption_points':self._num(self.ho_interrupt,'interrupção HO',True),'recovery_distance_m':self._num(self.recovery_distance,'distância recuperação'),'recovery_min_factor':self._num(self.recovery_min,'fator recuperação')},'services':{'ftp_download_size_gb':self._num(self.ftp_dl_size,'FTP DL'),'ftp_upload_size_gb':self._num(self.ftp_ul_size,'FTP UL'),'volte_recovery_points':self._num(self.volte_recovery,'recuperação VoLTE',True)},'fault_planning':{'minimum_natural_susceptibility':self._num(self.min_susceptibility,'susceptibilidade mínima')},'fault_selection':{'mode':self.mode.get(),'selected_faults':s}}
    def validate_only(self):
        try:
            c=self._config();self.log.delete('1.0','end');self.log.insert('end','PRÉ-ANÁLISE: APROVADA\n\n');self.log.insert('end',f"Timestamp: {c['mobility']['timestamp_mode']}\nModelo RF: {c['propagation']['model']}\nTop-K: {c['candidate_selection']['top_k']}\n");self.log.insert('end','\nMétricas: RSRP, RSRQ, SINR, CQI, BLER, TA, Tx Power, EARFCN, PCI, banda, throughput DL/UL, latência, jitter, packet loss, carga, interrupção e recuperação.\n');self.status.set('Configuração aprovada')
        except Exception as e:messagebox.showerror('Validação',str(e))
    def simulate(self):
        try:c=self._config()
        except Exception as e:messagebox.showerror('Validação',str(e));return
        out=Path(self.out.get());out.mkdir(parents=True,exist_ok=True);cfg_dir=out/'.gui_configs';cfg_dir.mkdir(parents=True,exist_ok=True);cp=cfg_dir/f'gui_config_{uuid.uuid4().hex}.yaml';cp.write_text(yaml.safe_dump(c,sort_keys=False,allow_unicode=True),encoding='utf-8');cmd=[sys.executable,str(Path(__file__).with_name('l3_ran_simulator.py')),'--route',self.route.get(),'--ran',self.ran.get(),'--config',str(cp),'--out-dir',str(out),'--geojson-spacing-m',self.spacing.get()]
        if self.route_sheet.get():cmd+=['--route-sheet',self.route_sheet.get()]
        if self.ran_sheet.get():cmd+=['--ran-sheet',self.ran_sheet.get()]
        self.log.delete('1.0','end');self.progress.set(.03);self.status.set('Executando...');threading.Thread(target=self._run,args=(cmd,),daemon=True).start()
    def _run(self,cmd):
        try:
            p=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1);self.proc=p
            for line in p.stdout:
                if line.startswith('[OUTPUT_DIR] '): self.q.put(('output_dir',line.split(' ',1)[1].strip()))
                self.q.put(('log',line))
            self.q.put(('done',str(p.wait())))
        except Exception as e:self.q.put(('error',str(e)))
    def _drain(self):
        try:
            while True:
                k,v=self.q.get_nowait()
                if k=='log':
                    self.log.insert('end',v);self.log.see('end')
                    for m,f in {'[1/7]':.12,'[2/7]':.28,'[3/7]':.42,'[4/7]':.56,'[5/7]':.72,'[6/7]':.88,'[7/7]':1}.items():
                        if m in v:self.progress.set(f);self.status.set(v.strip())
                elif k=='output_dir':
                    self.last_output_dir=v
                elif k=='done':
                    if v=='0':
                        self.progress.set(1);self.status.set('Concluída com integridade validada')
                        msg='Simulação concluída e validada.'
                        if getattr(self,'last_output_dir',None): msg+=f'\n\nSaída exclusiva:\n{self.last_output_dir}'
                        messagebox.showinfo('Concluído',msg)
                    else:self.status.set('Reprovada/interrompida');messagebox.showerror('Execução','Consulte o log.')
                elif k=='error':messagebox.showerror('Erro',v)
        except queue.Empty:pass
        self.after(100,self._drain)

if __name__=='__main__':App().mainloop()
