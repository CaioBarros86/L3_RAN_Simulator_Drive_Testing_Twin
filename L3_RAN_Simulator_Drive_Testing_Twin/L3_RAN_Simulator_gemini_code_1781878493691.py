import polars as pl
import numpy as np
import argparse
import sys
import customtkinter as ctk
from tkinter import filedialog, messagebox

# ==========================================
# CONSTANTES E PARÂMETROS DA REDE
# ==========================================
TX_POWER = 43.0
G_ANT = 15.0
L_CABLE = 2.0
H_UE = 1.5
FBR_MAX = 25.0

THRESH_A2 = -100.0
HYST_A2 = 5.0
HYST_A3 = 3.0

# ==========================================
# MOTOR MATEMÁTICO VETORIZADO (NUMPY BROADCASTING)
# ==========================================
def compute_rsrp_matrix(route_lat, route_lon, ran_lat, ran_lon, azim, tilt, h_ant, f_mhz):
    """
    Calcula a matriz RSRP de todos os pontos da rota contra todas as células de uma só vez.
    Retorna uma matriz de formato (N_pontos, M_celulas).
    """
    # 1. Distância Haversine Vetorizada
    # route_lat/lon: shape (N, 1) | ran_lat/lon: shape (1, M)
    lat1, lat2 = np.radians(route_lat), np.radians(ran_lat)
    lon1, lon2 = np.radians(route_lon), np.radians(ran_lon)
    
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = np.sin(dlat/2)**2 + np.cos(lat1)*np.cos(lat2)*np.sin(dlon/2)**2
    c_dist = 2 * np.arctan2(np.sqrt(a), np.sqrt(1 - a))
    d_km = 6371.0 * c_dist
    d_km = np.maximum(d_km, 0.01) # Evita log de zero e divisão por zero
    
    # 2. Perda de Propagação COST 231 Hata Vetorizada
    a_hue = 3.2 * (np.log10(11.75 * H_UE)**2) - 4.97
    Cm = 3.0
    l_path = (46.3 + 33.9 * np.log10(f_mhz) - 13.82 * np.log10(h_ant) 
              - a_hue + (44.9 - 6.55 * np.log10(h_ant)) * np.log10(d_km) + Cm)
    
    # 3. Perda 3D da Antena (Azimute e Elevação) Vetorizada
    angle_to_ue = np.degrees(np.arctan2(lon_ue - lon2, lat1 - lat2)) % 360
    delta_theta = np.abs(angle_to_ue - azim)
    delta_theta = np.minimum(delta_theta, 360 - delta_theta)
    l_azimuth = 12 * ((delta_theta / 65.0) ** 2)
    
    delta_h_meters = h_ant - H_UE
    d_meters = d_km * 1000
    phi_ue = np.degrees(np.arctan(delta_h_meters / d_meters))
    delta_phi = np.abs(tilt - phi_ue)
    l_elevation = 12 * ((delta_phi / 7.0) ** 2)
    
    l_ant = np.minimum(l_azimuth + l_elevation, FBR_MAX)
    
    # 4. Rayleigh Fading Randômico Vetorizado e Cálculo Final
    N_pontos, M_celulas = d_km.shape
    fading = np.random.uniform(-3.0, 3.0, size=(N_pontos, M_celulas))
    
    rsrp_matrix = TX_POWER - l_path - l_ant + G_ANT - L_CABLE + fading
    return rsrp_matrix

# ==========================================
# MÁQUINA DE ESTADOS L3 SUPER OTIMIZADA
# ==========================================
def simulate_drive_test_fast(route_file, ran_db_file, output_file="Simulacao_L3_DTTwin.csv"):
    print(f"[{sys._getframe().f_code.co_name}] Inicializando leitura de dados via Polars...")
    
    # Leitura ultrarrápida com Polars
    # Utilizamos o engine calamine nativo do Rust para planilhas Excel
    df_route = pl.read_csv(route_file)
    df_ran = pl.read_excel(ran_db_file, sheet_name='Dados RAN 4G', engine='calamine')
    
    # Extração de colunas para arrays Numpy para Broadcasting
    route_lat = df_route['Latitude'].to_numpy()[:, np.newaxis]
    route_lon = df_route['Longitude'].to_numpy()[:, np.newaxis]
    
    ran_lat = df_ran['Latitude Decimal'].to_numpy()[np.newaxis, :]
    ran_lon = df_ran['Longitude Decimal'].to_numpy()[np.newaxis, :]
    azim = df_ran['Azimute'].to_numpy()[np.newaxis, :]
    tilt = df_ran['Tilt Eletrico'].to_numpy()[np.newaxis, :]
    h_ant = df_ran['Altura'].to_numpy()[np.newaxis, :]
    f_mhz = df_ran['DlEarfcn'].to_numpy()[np.newaxis, :]
    
    print("Computando a matriz tridimensional de rádio-frequência (Numpy C-API)...")
    # A mágica acontece aqui: 100% da matemática é processada num único comando C-level
    rsrp_matrix = compute_rsrp_matrix(route_lat, route_lon, ran_lat, ran_lon, azim, tilt, h_ant, f_mhz)
    
    print("Executando Máquina de Estados L3 (Evento A2 -> A3)...")
    N = len(route_lat)
    
    # Pré-alocação de estruturas de saída em Python puro (mais rápido para loops sequenciais state-dependent)
    events = [""] * N
    statuses = [""] * N
    serving_idxs = [-1] * N
    recorded_rsrps = [None] * N
    
    curr_serving = -1
    
    # A Máquina de Estados é inerentemente sequencial, mas agora faz apenas buscas O(1) na memória
    for i in range(N):
        event_type = "Periodic"
        call_status = "Active"
        current_rsrp = None
        
        if curr_serving == -1:
            # Busca O(M) rápida na matriz C
            curr_serving = int(np.argmax(rsrp_matrix[i]))
            current_rsrp = rsrp_matrix[i, curr_serving]
            event_type = "Call Setup (MO)"
        else:
            current_rsrp = rsrp_matrix[i, curr_serving]
            
            # Checagem Radio Link Failure
            if current_rsrp < -116.0:
                event_type = "Drop Call (RLF)"
                call_status = "Disconnected"
                curr_serving = -1
            
            # Evento A2 Trigger (Varredura ativa)
            elif current_rsrp <= (THRESH_A2 - HYST_A2):
                best_neighbor = int(np.argmax(rsrp_matrix[i]))
                best_rsrp = rsrp_matrix[i, best_neighbor]
                
                # Evento A3 Trigger (Handover)
                if best_neighbor != curr_serving and best_rsrp > (current_rsrp + HYST_A3):
                    curr_serving = best_neighbor
                    current_rsrp = best_rsrp
                    event_type = "Handover Command (RRCReconfiguration)"
        
        events[i] = event_type
        statuses[i] = call_status
        serving_idxs[i] = curr_serving
        recorded_rsrps[i] = round(current_rsrp, 2) if current_rsrp is not None else None

    print("Montando o dataset final com Polars...")
    # Reconstrução extremamente rápida do DataFrame aproveitando a tipagem forte
    
    # Para extrair as IDs das eNodeBs de forma rápida, convertemos para Numpy primeiro
    enodeb_ids = df_ran['EnodebID'].to_numpy()
    cell_ids = df_ran['ID Célula'].to_numpy()
    pcis = df_ran['PCI'].to_numpy()
    earfcns = df_ran['DlEarfcn'].to_numpy()
    
    # Lidando com o caso onde o site foi desconectado (curr_serving == -1)
    safe_idxs = np.array([idx if idx != -1 else 0 for idx in serving_idxs])
    mask_connected = np.array(serving_idxs) != -1

    log_df = pl.DataFrame({
        "Timestamp": df_route['Timestamp'] if 'Timestamp' in df_route.columns else [f"T+{i}" for i in range(N)],
        "Latitude": route_lat.flatten(),
        "Longitude": route_lon.flatten(),
        "EnodebID": np.where(mask_connected, enodeb_ids[safe_idxs], None),
        "Cell ID": np.where(mask_connected, cell_ids[safe_idxs], None),
        "PCI": np.where(mask_connected, pcis[safe_idxs], None),
        "DlEarfcn": np.where(mask_connected, earfcns[safe_idxs], None),
        "RSRP": recorded_rsrps,
        "Event Type": events,
        "Call Status": statuses
    })

    log_df.write_csv(output_file, separator=";")
    print(f"Simulação de alta performance finalizada. Salvo em: {output_file}")
    return True

# ==========================================
# INTERFACES (GUI E CLI)
# ==========================================
class SimulatorGUI(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("DT Twin Simulator - High Performance Edition")
        self.geometry("550x350")
        ctk.set_appearance_mode("dark")
        
        self.route_path = ctk.StringVar()
        self.ran_path = ctk.StringVar()
        
        self.label_title = ctk.CTkLabel(self, text="Motor Otimizado L3 (Polars/Numpy)", font=ctk.CTkFont(size=18, weight="bold"))
        self.label_title.pack(pady=20)
        
        self.frame_route = ctk.CTkFrame(self)
        self.frame_route.pack(pady=10, padx=20, fill="x")
        self.btn_route = ctk.CTkButton(self.frame_route, text="Rota (CSV)", command=self.load_route)
        self.btn_route.pack(side="left", padx=10, pady=10)
        self.lbl_route = ctk.CTkLabel(self.frame_route, textvariable=self.route_path, text_color="gray")
        self.lbl_route.pack(side="left", padx=10)
        
        self.frame_ran = ctk.CTkFrame(self)
        self.frame_ran.pack(pady=10, padx=20, fill="x")
        self.btn_ran = ctk.CTkButton(self.frame_ran, text="Base RAN (XLSX)", command=self.load_ran)
        self.btn_ran.pack(side="left", padx=10, pady=10)
        self.lbl_ran = ctk.CTkLabel(self.frame_ran, textvariable=self.ran_path, text_color="gray")
        self.lbl_ran.pack(side="left", padx=10)
        
        self.btn_run = ctk.CTkButton(self, text="Executar Processamento", command=self.run_simulation, fg_color="#28a745", hover_color="#218838")
        self.btn_run.pack(pady=25)

    def load_route(self):
        file = filedialog.askopenfilename(filetypes=[("CSV Files", "*.csv")])
        if file: self.route_path.set(file)

    def load_ran(self):
        file = filedialog.askopenfilename(filetypes=[("Excel Files", "*.xlsx")])
        if file: self.ran_path.set(file)

    def run_simulation(self):
        if not self.route_path.get() or not self.ran_path.get():
            messagebox.showerror("Aviso", "Selecione Rota e Base RAN.")
            return
        try:
            simulate_drive_test_fast(self.route_path.get(), self.ran_path.get())
            messagebox.showinfo("Sucesso", "Simulação concluída rapidamente.")
        except Exception as e:
            messagebox.showerror("Erro Fatal", f"Falha na simulação: {str(e)}")

def cli_mode():
    parser = argparse.ArgumentParser(description="DT Twin - Motor Polars de Alta Performance")
    parser.add_argument("--route", type=str, required=True, help="Arquivo CSV da Rota.")
    parser.add_argument("--ran", type=str, required=True, help="Arquivo XLSX da Base RAN.")
    parser.add_argument("--out", type=str, default="Simulacao_L3_DTTwin_Fast.csv", help="Saída.")
    
    args = parser.parse_args()
    simulate_drive_test_fast(args.route, args.ran, args.out)

if __name__ == "__main__":
    if len(sys.argv) > 1:
        cli_mode()
    else:
        app = SimulatorGUI()
        app.mainloop()