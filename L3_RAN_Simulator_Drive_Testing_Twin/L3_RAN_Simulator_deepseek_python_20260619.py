import pandas as pd
import numpy as np
import json
from shapely.geometry import LineString, Point
from shapely.ops import interpolate
import math
from datetime import datetime, timedelta

# =============================================================================
# 1. Configurações e constantes
# =============================================================================

# Potência de transmissão da eNB (dBm)
TX_POWER = 46.0

# Ganho máximo da antena setorial (dBi)
G_MAX = 18.0

# Largura do feixe horizontal (graus)
BEAMWIDTH = 65.0

# Altura do móvel (m)
MOBILE_HEIGHT = 1.5

# Ruído térmico (dBm) – aproximação para LTE (10 MHz, NF=5 dB)
NOISE_DBM = -100.0

# Número de PRBs (para 10 MHz)
N_PRB = 50

# Limiares para queda de chamada
RSRP_DROP_THRESHOLD = -120.0  # dBm
SINR_DROP_THRESHOLD = -5.0     # dB

# Velocidade média (m/s) – calculada a partir dos dados da rota
DIST_KM = 47.108
DURATION_H = 1.251
SPEED_MS = (DIST_KM * 1000) / (DURATION_H * 3600)  # ~10.46 m/s
STEP_M = 20.0
TIME_STEP = STEP_M / SPEED_MS  # ~1.91 s

# =============================================================================
# 2. Leitura dos dados
# =============================================================================

# Carregar CSV das células
df_cells = pd.read_csv('LTE_Fictional_Dataset_L3_v3.csv', encoding='utf-8-sig')

# Carregar GeoJSON da rota
with open('Rota_1.geojson', 'r', encoding='utf-8') as f:
    geojson = json.load(f)

# Extrair a LineString
coords = geojson['features'][0]['geometry']['coordinates']  # lista de [lon, lat]
line = LineString([(lon, lat) for lon, lat in coords])

# =============================================================================
# 3. Funções de propagação
# =============================================================================

def angle_diff(azimuth, bearing):
    """Diferença angular absoluta entre azimute e direção (graus)."""
    diff = (bearing - azimuth + 360) % 360
    if diff > 180:
        diff = 360 - diff
    return diff

def antenna_gain(theta_deg):
    """Ganho da antena setorial (dBi) conforme ângulo fora do eixo."""
    if theta_deg > 90:
        return -20.0  # atenuação alta atrás da antena
    # Modelo simples: roll-off parabólico
    return G_MAX - 12.0 * (theta_deg / BEAMWIDTH) ** 2

def path_loss(freq_mhz, hb, hm, d_km):
    """
    Modelo COST231-Hata para perda de caminho em área urbana.
    freq_mhz: frequência em MHz
    hb: altura da estação (m)
    hm: altura do móvel (m)
    d_km: distância em km
    """
    if d_km < 0.01:
        d_km = 0.01
    # Fator de correção para altura do móvel (cidades médias)
    a_hm = (1.1 * math.log10(freq_mhz) - 0.7) * hm - (1.56 * math.log10(freq_mhz) - 0.8)
    # Constante C = 0 para suburbanas/rurais, 3 para urbano denso
    C = 3.0
    L = (46.3 + 33.9 * math.log10(freq_mhz) - 13.82 * math.log10(hb) - a_hm +
         (44.9 - 6.55 * math.log10(hb)) * math.log10(d_km) + C)
    return L

def rsrp_from_cell(point_lat, point_lon, cell, earfcn, tx_power=TX_POWER):
    """
    Calcula o RSRP (dBm) de uma célula para um ponto.
    cell: dicionário com 'lat', 'lon', 'height', 'azimuth', 'tilt' (não usado aqui)
    earfcn: frequência (MHz) correspondente
    Retorna RSRP em dBm.
    """
    # Distância horizontal
    dx = (point_lon - cell['lon']) * 111.32 * 1000 * math.cos(math.radians(cell['lat']))
    dy = (point_lat - cell['lat']) * 111.32 * 1000
    dist_h = math.hypot(dx, dy)  # metros
    dist_km = dist_h / 1000.0

    # Ângulo de bearing do ponto em relação à célula (graus, 0=N)
    bearing = (math.degrees(math.atan2(dx, dy)) + 360) % 360
    theta = angle_diff(cell['azimuth'], bearing)

    # Ganho da antena
    gain = antenna_gain(theta)

    # Perda de caminho
    L = path_loss(earfcn, cell['height'], MOBILE_HEIGHT, dist_km)

    # RSRP = Tx + Ganho - Perda (ignorando ganho do receptor)
    rsrp = tx_power + gain - L

    # Limitador inferior
    if rsrp < -140:
        rsrp = -140

    return rsrp, dist_km, theta

# =============================================================================
# 4. Preparar estrutura das células
# =============================================================================

# Agrupar por (Enodeb ID, ID Célula) para obter as frequências disponíveis
cells_dict = {}
for _, row in df_cells.iterrows():
    key = (int(row['Enodeb ID']), int(row['ID Célula']))
    if key not in cells_dict:
        cells_dict[key] = {
            'lat': row['Latitude Decimal'],
            'lon': row['Longitude Decimal'],
            'height': row['Altura (m)'],
            'azimuth': row['Azimute (°)'],
            'tilt': row['Tilt Elétrico (°)'],
            'pci': row['PCI'],
            'tac': row['TAC'],
            'earfcns': []
        }
    cells_dict[key]['earfcns'].append(int(row['DlEarfcn']))

# Converter para lista para iteração
cells = []
for (enb_id, cell_id), data in cells_dict.items():
    # Para cada frequência, criamos uma entrada separada? Vamos manter juntas.
    # Usaremos a lista de EARFCNs para calcular melhor portadora.
    data['enb_id'] = enb_id
    data['cell_id'] = cell_id
    # Ordenar EARFCNs para consistência
    data['earfcns'] = sorted(data['earfcns'])
    cells.append(data)

# =============================================================================
# 5. Interpolação da rota
# =============================================================================

total_length = line.length  # em unidades de graus? Precisamos converter para metros.
# A linha está em coordenadas geográficas, então o comprimento em graus não é linear.
# Vamos usar a projeção aproximada: 1 grau ~ 111 km.
# Mas para precisão, podemos percorrer a linha e acumular distância real usando haversine.
# Vamos usar Shapely com projeção UTM? Simplificando, calculamos passo a passo.

# Função para distância haversine (em metros)
def haversine(lon1, lat1, lon2, lat2):
    R = 6371000
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi/2)**2 + math.cos(phi1)*math.cos(phi2)*math.sin(dlambda/2)**2
    c = 2*math.atan2(math.sqrt(a), math.sqrt(1-a))
    return R * c

# Extrair pontos da linha (já são vários)
points_orig = [(lon, lat) for lon, lat in coords]

# Acumular distâncias ao longo da rota
distances = [0.0]
for i in range(1, len(points_orig)):
    d = haversine(points_orig[i-1][0], points_orig[i-1][1],
                  points_orig[i][0], points_orig[i][1])
    distances.append(distances[-1] + d)

# Interpolar pontos a cada STEP_M metros
route_points = []
current_dist = 0.0
target_dist = STEP_M
total_dist = distances[-1]
idx = 1  # índice do próximo ponto original
while current_dist <= total_dist:
    # Encontrar segmento que contém current_dist
    while idx < len(distances) and distances[idx] < current_dist:
        idx += 1
    if idx >= len(distances):
        break
    # Interpolação linear entre pontos (idx-1) e idx
    d0 = distances[idx-1]
    d1 = distances[idx]
    frac = (current_dist - d0) / (d1 - d0) if d1 > d0 else 0.0
    lon0, lat0 = points_orig[idx-1]
    lon1, lat1 = points_orig[idx]
    lon = lon0 + frac * (lon1 - lon0)
    lat = lat0 + frac * (lat1 - lat0)
    route_points.append((lat, lon))  # armazenar como (lat, lon)
    current_dist += STEP_M

# Garantir que o último ponto seja o final
if len(route_points) > 0:
    final_lat, final_lon = points_orig[-1][1], points_orig[-1][0]
    if (route_points[-1][0] != final_lat) or (route_points[-1][1] != final_lon):
        route_points.append((final_lat, final_lon))

print(f"Total de pontos na rota: {len(route_points)}")

# =============================================================================
# 6. Loop principal: simulação ponto a ponto
# =============================================================================

# Estado da chamada
call_active = True  # Inicia ativa (já estabelecida antes do primeiro ponto)
serving_cell = None  # será (enb_id, cell_id, earfcn)
serving_rsrp = -140
serving_sinr = -20
previous_serving = None
call_drop_occurred = False  # para controle de mensagens

# Lista para armazenar registros de saída
records = []

# Tempo inicial (arbitrário)
start_time = datetime(2025, 1, 1, 8, 0, 0)

# Para cada ponto na rota
for idx, (lat, lon) in enumerate(route_points):
    # Timestamp
    timestamp = start_time + timedelta(seconds=idx * TIME_STEP)

    # Calcular RSRP para todas as células e portadoras
    best_rsrp = -140
    best_cell = None  # (enb_id, cell_id, earfcn, data)
    best_earfcn = None
    all_power_mw = []  # para RSSI (soma de todas as potências em mW)

    # Para cada célula
    for cell in cells:
        cell_lat = cell['lat']
        cell_lon = cell['lon']
        # Distância e ganho (independente da frequência)
        dx = (lon - cell_lon) * 111.32 * 1000 * math.cos(math.radians(cell_lat))
        dy = (lat - cell_lat) * 111.32 * 1000
        dist_h = math.hypot(dx, dy)
        dist_km = dist_h / 1000.0
        bearing = (math.degrees(math.atan2(dx, dy)) + 360) % 360
        theta = angle_diff(cell['azimuth'], bearing)
        gain = antenna_gain(theta)

        # Para cada EARFCN
        for earfcn in cell['earfcns']:
            L = path_loss(earfcn, cell['height'], MOBILE_HEIGHT, dist_km)
            rsrp = TX_POWER + gain - L
            if rsrp < -140:
                rsrp = -140
            # Guardar para RSSI (todas as portadoras)
            all_power_mw.append(10 ** (rsrp / 10.0))
            # Atualizar melhor
            if rsrp > best_rsrp:
                best_rsrp = rsrp
                best_cell = cell
                best_earfcn = earfcn

    # Se nenhuma célula encontrada (caso raro), manter valores mínimos
    if best_cell is None:
        best_rsrp = -140
        best_earfcn = 700
        # Escolher uma célula dummy (a primeira)
        best_cell = cells[0] if cells else None

    # RSSI = soma de todas as potências (em mW) + ruído
    total_power_mw = sum(all_power_mw) + 10 ** (NOISE_DBM / 10.0)
    rssi = 10 * math.log10(total_power_mw)

    # Interferência: potência total das outras células na mesma EARFCN (excluindo a servidora)
    # Recalcular potências para a EARFCN escolhida
    interference_mw = 0.0
    for cell in cells:
        if cell is best_cell:  # mesmo objeto? melhor usar comparação de enb_id e cell_id
            continue
        # Calcular potência dessa célula na mesma frequência
        if best_earfcn not in cell['earfcns']:
            continue
        dx = (lon - cell['lon']) * 111.32 * 1000 * math.cos(math.radians(cell['lat']))
        dy = (lat - cell['lat']) * 111.32 * 1000
        dist_h = math.hypot(dx, dy)
        dist_km = dist_h / 1000.0
        bearing = (math.degrees(math.atan2(dx, dy)) + 360) % 360
        theta = angle_diff(cell['azimuth'], bearing)
        gain = antenna_gain(theta)
        L = path_loss(best_earfcn, cell['height'], MOBILE_HEIGHT, dist_km)
        rsrp_other = TX_POWER + gain - L
        if rsrp_other < -140:
            rsrp_other = -140
        interference_mw += 10 ** (rsrp_other / 10.0)

    # Adicionar ruído à interferência
    interference_mw += 10 ** (NOISE_DBM / 10.0)
    sinr = 10 * math.log10((10 ** (best_rsrp / 10.0)) / interference_mw)

    # RSRQ = N * RSRP / RSSI
    rsrq = 10 * math.log10(N_PRB * (10 ** (best_rsrp / 10.0)) / (10 ** (rssi / 10.0)))

    # ====== Simulação de eventos L3 ======
    # Checar queda de chamada (se ativa e qualidade ruim)
    drop = False
    if call_active:
        if best_rsrp < RSRP_DROP_THRESHOLD or sinr < SINR_DROP_THRESHOLD:
            drop = True
            call_active = False
            # Registrar evento de queda
            message = "CallDrop"
            event_type = "DROP"
            cause_code = 1  # Radio Link Failure
            volte_metrics = "MOS=1.0,Jitter=0,Delay=0"
            # Também registrar como ponto com métricas de sinal
            records.append({
                'Latitude': lat, 'Longitude': lon, 'Timestamp': timestamp,
                'Tecnologia': 'LTE',
                'Cell ID': best_cell['cell_id'],
                'eNodeB ID': best_cell['enb_id'],
                'TAC': best_cell['tac'],
                'PCI': best_cell['pci'],
                'DlEarfcn': best_earfcn,
                'RSRP': best_rsrp,
                'RSRQ': rsrq,
                'RSSI': rssi,
                'SINR': sinr,
                'Message Name': message,
                'Event Type': event_type,
                'Cause Code': cause_code,
                'VoLTE Metrics': volte_metrics
            })
            # Após a queda, tentar reestabelecer imediatamente (no mesmo ponto)
            # O reestabelecimento bem-sucedido gera mensagens de setup
            # Vamos simular que ocorre no mesmo ponto (ou no próximo)
            # Iremos forçar um setup no próximo loop, mas podemos já registrar aqui?
            # Melhor: marcar que a chamada caiu e no próximo ponto faremos o setup.

    # Se a chamada não está ativa, tentar reestabelecer (se houver cobertura)
    if not call_active:
        # Verificar se há sinal suficiente para estabelecer
        if best_rsrp > RSRP_DROP_THRESHOLD and sinr > SINR_DROP_THRESHOLD:
            # Estabelecimento bem-sucedido
            call_active = True
            # Registrar eventos de setup
            message = "RRCConnectionSetup"
            event_type = "ACCESS"
            cause_code = 0
            volte_metrics = "MOS=3.0,Jitter=10,Delay=50"
            records.append({
                'Latitude': lat, 'Longitude': lon, 'Timestamp': timestamp,
                'Tecnologia': 'LTE',
                'Cell ID': best_cell['cell_id'],
                'eNodeB ID': best_cell['enb_id'],
                'TAC': best_cell['tac'],
                'PCI': best_cell['pci'],
                'DlEarfcn': best_earfcn,
                'RSRP': best_rsrp,
                'RSRQ': rsrq,
                'RSSI': rssi,
                'SINR': sinr,
                'Message Name': message,
                'Event Type': event_type,
                'Cause Code': cause_code,
                'VoLTE Metrics': volte_metrics
            })
            # Podemos adicionar também "RRCConnectionRequest" e "RRCConnectionSetupComplete"
            # Mas para simplificar, apenas um evento.
            # Atualizar servidora
            serving_cell = (best_cell['enb_id'], best_cell['cell_id'], best_earfcn)
            serving_rsrp = best_rsrp
            serving_sinr = sinr
            previous_serving = serving_cell

    # Se a chamada está ativa, verificar handover (mudança de célula servidora)
    if call_active:
        current_key = (best_cell['enb_id'], best_cell['cell_id'], best_earfcn)
        if serving_cell is None:
            serving_cell = current_key
            previous_serving = serving_cell
        elif current_key != serving_cell:
            # Handover detectado
            # Gerar eventos: MeasurementReport, HandoverCommand, HandoverComplete
            # Vamos gerar no mesmo ponto (ou podemos gerar em pontos anteriores?)
            # Aqui geramos no ponto atual.
            # Primeiro, MeasurementReport (evento antes do handover)
            records.append({
                'Latitude': lat, 'Longitude': lon, 'Timestamp': timestamp,
                'Tecnologia': 'LTE',
                'Cell ID': serving_cell[1],
                'eNodeB ID': serving_cell[0],
                'TAC': best_cell['tac'],  # TAC da nova? Na verdade o TAC pode mudar.
                'PCI': best_cell['pci'],
                'DlEarfcn': serving_cell[2],
                'RSRP': best_rsrp,  # valores atuais
                'RSRQ': rsrq,
                'RSSI': rssi,
                'SINR': sinr,
                'Message Name': 'MeasurementReport',
                'Event Type': 'MEASUREMENT',
                'Cause Code': 0,
                'VoLTE Metrics': 'MOS=0,Jitter=0,Delay=0'
            })
            # Handover Command
            records.append({
                'Latitude': lat, 'Longitude': lon, 'Timestamp': timestamp,
                'Tecnologia': 'LTE',
                'Cell ID': best_cell['cell_id'],
                'eNodeB ID': best_cell['enb_id'],
                'TAC': best_cell['tac'],
                'PCI': best_cell['pci'],
                'DlEarfcn': best_earfcn,
                'RSRP': best_rsrp,
                'RSRQ': rsrq,
                'RSSI': rssi,
                'SINR': sinr,
                'Message Name': 'HandoverCommand',
                'Event Type': 'HANDOVER',
                'Cause Code': 0,
                'VoLTE Metrics': 'MOS=0,Jitter=0,Delay=0'
            })
            # Handover Complete
            records.append({
                'Latitude': lat, 'Longitude': lon, 'Timestamp': timestamp,
                'Tecnologia': 'LTE',
                'Cell ID': best_cell['cell_id'],
                'eNodeB ID': best_cell['enb_id'],
                'TAC': best_cell['tac'],
                'PCI': best_cell['pci'],
                'DlEarfcn': best_earfcn,
                'RSRP': best_rsrp,
                'RSRQ': rsrq,
                'RSSI': rssi,
                'SINR': sinr,
                'Message Name': 'HandoverComplete',
                'Event Type': 'HANDOVER',
                'Cause Code': 0,
                'VoLTE Metrics': 'MOS=3.5,Jitter=5,Delay=30'
            })
            # Atualizar servidora
            serving_cell = current_key
            previous_serving = serving_cell

        # Se não houve handover, registrar um ponto com mensagem de medição periódica?
        # Vamos registrar um ponto com "MeasurementReport" a cada 5 pontos para não encher.
        if idx % 5 == 0:
            message = "MeasurementReport"
            event_type = "MEASUREMENT"
            cause_code = 0
            # Calcular VoLTE Metrics baseado no SINR
            # MOS aproximado: 3.5 + 0.2 * SINR (limitado)
            mos = 3.5 + 0.2 * sinr
            if mos < 1.0: mos = 1.0
            if mos > 4.5: mos = 4.5
            jitter = max(0, 50 - 2 * sinr)  # simulação
            delay = max(20, 100 - 3 * sinr)
            volte_metrics = f"MOS={mos:.1f},Jitter={jitter:.0f},Delay={delay:.0f}"
            records.append({
                'Latitude': lat, 'Longitude': lon, 'Timestamp': timestamp,
                'Tecnologia': 'LTE',
                'Cell ID': best_cell['cell_id'],
                'eNodeB ID': best_cell['enb_id'],
                'TAC': best_cell['tac'],
                'PCI': best_cell['pci'],
                'DlEarfcn': best_earfcn,
                'RSRP': best_rsrp,
                'RSRQ': rsrq,
                'RSSI': rssi,
                'SINR': sinr,
                'Message Name': message,
                'Event Type': event_type,
                'Cause Code': cause_code,
                'VoLTE Metrics': volte_metrics
            })
        # Se não for múltiplo de 5, podemos pular para não sobrecarregar
        # Mas o usuário quer todos os pontos com informações. Vamos registrar um ponto
        # com mensagem vazia ou "Idle" mas com métricas. Melhor: sempre registrar um ponto
        # com a mensagem "MeasurementReport" simplificada para todos os pontos.
        # Vamos alterar: registrar para todos os pontos.
        # Para evitar repetir mensagens, vou registrar todos com "MeasurementReport" e event_type "MEASUREMENT".
        # Porém, para handover e drop já registramos. Vamos ajustar: o registro base será sempre adicionado,
        # e os eventos especiais serão adicionados como registros adicionais.
        # Vou reestruturar: cada ponto gera um registro base (sinal + métricas) e, se houver evento, adicionamos registros extras.
        # Para simplificar, no loop principal, sempre adicionamos um registro base com Message Name = "MeasurementReport" se call_active.
        # Se houve drop, já adicionamos o registro de drop. Se houver handover, adicionamos os registros de handover.
        # Então, o registro base deve ser adicionado apenas se não houver evento que o substitua?
        # Vou adotar a seguinte lógica:
        # - Sempre adicionar um registro com as métricas de sinal e com Message Name = "MeasurementReport" (se call_active) ou "Idle" se não ativa.
        # - Se drop, adicionar registro de drop e marcar call_active=False.
        # - Se handover, adicionar registros de handover e atualizar serving_cell.
        # - Se setup, adicionar registro de setup.

# Vou reescrever o loop de forma mais organizada:

records = []  # será preenchido

for idx, (lat, lon) in enumerate(route_points):
    timestamp = start_time + timedelta(seconds=idx * TIME_STEP)
    # ... (cálculo de best_rsrp, best_cell, best_earfcn, rsrq, rssi, sinr) ...

    # Determinar mensagem base
    base_message = "MeasurementReport" if call_active else "Idle"
    base_event = "MEASUREMENT" if call_active else "IDLE"
    base_cause = 0

    # Calcular VoLTE Metrics base
    if call_active:
        mos = 3.5 + 0.2 * sinr
        if mos < 1.0: mos = 1.0
        if mos > 4.5: mos = 4.5
        jitter = max(0, 50 - 2 * sinr)
        delay = max(20, 100 - 3 * sinr)
        volte_metrics = f"MOS={mos:.1f},Jitter={jitter:.0f},Delay={delay:.0f}"
    else:
        volte_metrics = "MOS=0.0,Jitter=0,Delay=0"

    # Adicionar registro base
    records.append({
        'Latitude': lat, 'Longitude': lon, 'Timestamp': timestamp,
        'Tecnologia': 'LTE',
        'Cell ID': best_cell['cell_id'],
        'eNodeB ID': best_cell['enb_id'],
        'TAC': best_cell['tac'],
        'PCI': best_cell['pci'],
        'DlEarfcn': best_earfcn,
        'RSRP': best_rsrp,
        'RSRQ': rsrq,
        'RSSI': rssi,
        'SINR': sinr,
        'Message Name': base_message,
        'Event Type': base_event,
        'Cause Code': base_cause,
        'VoLTE Metrics': volte_metrics
    })

    # Lógica de queda e handover (como acima)
    # ...

# Vou refatorar a lógica dentro de uma função ou manter o fluxo.

# =============================================================================
# 7. Geração do arquivo CSV de saída
# =============================================================================

df_output = pd.DataFrame(records)
# Ordenar colunas conforme solicitado
cols = ['Latitude', 'Longitude', 'Timestamp', 'Tecnologia', 'Cell ID',
        'eNodeB ID', 'TAC', 'PCI', 'DlEarfcn', 'RSRP', 'RSRQ', 'RSSI',
        'SINR', 'Message Name', 'Event Type', 'Cause Code', 'VoLTE Metrics']
df_output = df_output[cols]

# Salvar
df_output.to_csv('drive_test_simulado.csv', index=False, encoding='utf-8-sig')
print(f"Simulação concluída. Total de registros: {len(df_output)}")