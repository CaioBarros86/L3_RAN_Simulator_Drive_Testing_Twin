INSTRUÇÕES PARA SIMULAÇÃO


++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
Primeira simulação

Há duas formas simples.

Opção A — arquivo BAT

Execute:

run_example_windows.bat

Você também pode dar dois cliques nesse arquivo pelo Windows Explorer.

Opção B — linha de comando

Execute:

python l3_ran_simulator.py --route examples\route_example.csv --ran examples\ran_example.csv --config config_example.yaml --out-dir output_example

A execução deverá mostrar:

[1/5] Lendo e validando rota...
[2/5] Lendo, normalizando e validando RAN...
[3/5] Executando propagação, eventos L3 e injeção de falhas...
[4/5] Gravando saídas...
[5/5] Simulação concluída.

++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++

Como interpretar as saídas
simulated_drive_test.csv

É o arquivo que representa o drive test observado.

Ele contém:

coordenadas;
serving cell;
PCI;
EARFCN;
frequência;
RSRP observado;
melhor vizinha;
estado das medições;
evento L3;
handover target;
throughput;
latência;
falhas observadas;
indicadores de corrupção.

Esse é o arquivo mais próximo daquele que será consumido por uma ferramenta de análise de DT.

simulation_ground_truth.parquet

É o registro técnico verdadeiro da simulação.

Além do que aparece no arquivo DT, contém:

RSRP verdadeiro;
falhas reais;
serving interno;
valores antes da corrupção;
candidatos físicos e lógicos;
razão do evento;
modelo de propagação.

Exemplo:

RSRP verdadeiro: -103.5 dBm
RSRP observado: 1111
Data Quality Flag: CORRUPTED_1111

Esse arquivo é fundamental para validar algoritmos de RCA e detecção.

fault_manifest.json

Registra cada falha injetada ou derivada:

{
  "fault_id": "F_MOB_001",
  "name": "Missing Neighbor",
  "family": "mobility",
  "point_index": 12,
  "source_cell": "SITE_A_1",
  "target_cell": "SITE_B_2",
  "cause": "Neighbor absent from logical measurement list",
  "result": "Target removed from logical measurement list"
}
simulation_summary.json

Registra:

versão;
seed;
modelo de propagação;
quantidade de pontos;
quantidade de células;
tempo de execução;
hashes dos arquivos;
premissas da simulação.
++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++

Falhas já configuradas no exemplo

Abra:

config_example.yaml

O cenário inicial inclui quatro falhas ativas.

Dados corrompidos 1111
- id: F_DATA_001
  name: Dados Corrompidos 1111
  type: data_corruption_1111
  enabled: true
  scope:
    start_point: 18
    end_point: 20

Entre os pontos 18 e 20, o RSRP observado será substituído por 1111.

O valor verdadeiro continuará no ground truth.

Missing Neighbor
- id: F_MOB_001
  name: Missing Neighbor
  type: missing_neighbor
  enabled: true
  target_cell: SITE_B_2
  scope:
    start_point: 8
    end_point: 22

A célula SITE_B_2 continua existindo fisicamente, mas é removida da lista lógica de vizinhas entre os pontos 8 e 22.

Isso permite gerar o cenário:

Sinal da célula existe
→ célula seria boa candidata
→ relação lógica ausente
→ handover não ocorre
Target degradado
- id: F_MOB_002
  name: Target Degradado
  type: target_degraded
  enabled: true
  target_cell: SITE_C_3
  outcome: return_to_source
  scope:
    start_point: 25
    end_point: 32

Quando a SITE_C_3 for escolhida como destino dentro dessa janela, o handover falhará e o UE permanecerá na célula origem.

Congestionamento
- id: F_PERF_001
  name: Congestionamento
  type: congestion
  enabled: true
  source_cell: SITE_A_1
  throughput_factor: 0.35
  latency_penalty_ms: 80

Quando a serving for SITE_A_1:

o throughput será reduzido para 35% do valor estimado;
a latência receberá uma penalidade de 80 ms.
++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
Como ativar uma falha de acesso

No arquivo já existem exemplos desativados.

RRC Setup Failure

Localize:

- id: F_ACC_001
  name: RRC Setup Failure
  type: rrc_setup_failure
  enabled: false

Altere para:

enabled: true

Como o escopo está no ponto zero:

scope:
  start_point: 0
  end_point: 0

a primeira tentativa de conexão deverá falhar.

No ponto seguinte, o simulador tentará uma nova entrada na rede.

Attach Reject

Proceda da mesma forma:

- id: F_ACC_002
  name: Attach Reject
  type: attach_reject
  enabled: true

Execute novamente usando outra pasta:

python l3_ran_simulator.py --route examples\route_example.csv --ran examples\ran_example.csv --config config_example.yaml --out-dir output_attach_reject

Usar pastas diferentes facilita a comparação entre cenários.
++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
Como criar um Handover Failure

Acrescente à seção faults:

- id: F_MOB_003
  name: Handover Failure A-B
  family: mobility
  type: handover_failure
  enabled: true
  probability: 1.0
  source_cell: SITE_A_1
  target_cell: SITE_B_2
  outcome: return_to_source
  scope:
    start_point: 0
    end_point: 39
  cause: Simulated X2 or target execution failure

Resultados possíveis para outcome:

outcome: return_to_source

Mantém o UE na origem.

outcome: rlf

Provoca perda da conexão.

outcome: disconnected

Também encerra a conexão.
++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
Como utilizar probabilidade

Uma falha não precisa ocorrer em todas as oportunidades.

Exemplo:

probability: 0.20

Isso representa uma chance de 20% em cada condição elegível.

Como a ferramenta usa uma seed fixa:

simulation:
  random_seed: 20260619

a execução será reproduzível.

Ao executar novamente sem alterar a seed, as mesmas falhas probabilísticas deverão ocorrer nos mesmos pontos.

Para criar uma nova realização estatística:

random_seed: 20260620
++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
Como selecionar o modelo de propagação

No arquivo:

propagation:
  model: cost231_hata

O protótipo aceita:

model: cost231_hata

ou:

model: 3gpp_uma

Para o modelo UMa simplificado, também pode definir:

uma_condition: los

ou:

uma_condition: nlos

Execute cada cenário em uma pasta diferente:

python l3_ran_simulator.py --route examples\route_example.csv --ran examples\ran_example.csv --config config_cost231.yaml --out-dir output_cost231
python l3_ran_simulator.py --route examples\route_example.csv --ran examples\ran_example.csv --config config_uma.yaml --out-dir output_uma

Depois compare:

serving cell;
RSRP;
pontos A2;
handovers;
falhas de cobertura;
throughput.
++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
Como utilizar sua rota real

O arquivo mínimo precisa conter:

Latitude,Longitude
-8.0500,-34.9200
-8.0498,-34.9196

Pode também conter:

Route Point ID,Timestamp,Latitude,Longitude
1,2026-06-19 10:00:00,-8.0500,-34.9200
2,2026-06-19 10:00:01,-8.0498,-34.9196

Os nomes reconhecidos incluem variações como:

Latitude;
lat;
Longitude;
lon;
lng;
Timestamp;
Route Point ID;
point_id.

O timestamp é registrado, mas não é utilizado para TTT ou timers.
++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
Como utilizar sua base RAN

Campos mínimos:

EnodebID
ID Célula
Latitude Decimal
Longitude Decimal
Azimute
Tilt Eletrico
Altura
DlEarfcn
PCI

Recomenda-se também:

Cell Key
Tilt Mecanico
Reference Power dBm
Ganho Antena
Perda Cabo
HPBW
VHPBW
FBR

Exemplo:

EnodebID,ID Célula,Cell Key,Latitude Decimal,Longitude Decimal,Azimute,Tilt Eletrico,Altura,DlEarfcn,PCI
1001,1,SITE_A_1,-8.0495,-34.9195,45,4,35,1300,101

A ferramenta converte DlEarfcn para frequência. Não trata o EARFCN como MHz.

Bandas LTE inicialmente incluídas:

1;
2;
3;
4;
5;
7;
8;
12;
13;
17;
20;
25;
26;
28;
38;
40;

EARFCNs não reconhecidos são excluídos da simulação.
++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
Uso de arquivo XLSX

A ferramenta também aceita XLSX:

python l3_ran_simulator.py --route rota.xlsx --route-sheet Rota --ran RAN_Fisicos.xlsx --ran-sheet "Dados RAN 4G" --config config_example.yaml --out-dir output_real

O nome da aba só precisa ser informado para arquivos Excel.

Para CSV ou Parquet, omita:

--route-sheet
--ran-sheet
++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
Precedência L3 implementada

A ordem aplicada em cada ponto é:

1. Verificar se o UE está conectado
2. Avaliar acesso ou reentrada, quando desconectado
3. Calcular serving e vizinhas físicas
4. Remover Missing Neighbors da lista lógica
5. Com medições ativas, avaliar A1 primeiro
6. A1 revoga as medições
7. Sem A1, A2 pode ativar as medições
8. A3 e A4 só são avaliados com medições ativas
9. Executar handover imediatamente
10. Aplicar falha de handover ou target degradado
11. Avaliar perda de cobertura
12. Calcular desempenho
13. Aplicar corrupção ao arquivo observado

Não foram incluídos:

Time-to-Trigger;
CIO;
offsets de frequência;
timers;
GPU.
++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
Primeiro roteiro de testes recomendado

Execute os testes em sequência, sempre usando uma pasta diferente.

Cenário 1 — baseline sem falhas

Altere todas as falhas para:

enabled: false

Execute:

python l3_ran_simulator.py --route examples\route_example.csv --ran examples\ran_example.csv --config config_example.yaml --out-dir output_01_baseline
Cenário 2 — corrupção de dados

Ative somente:

type: data_corruption_1111

Saída:

output_02_data_corruption
Cenário 3 — Missing Neighbor

Ative somente:

type: missing_neighbor

Saída:

output_03_missing_neighbor
Cenário 4 — Target degradado

Ative somente:

type: target_degraded

Saída:

output_04_target_degraded
Cenário 5 — congestionamento

Ative somente:

type: congestion

Saída:

output_05_congestion
Cenário 6 — múltiplas falhas

Ative todas e observe a combinação:

output_06_combined

A comparação deve ser feita principalmente entre:

simulation_ground_truth.parquet;
simulated_drive_test.csv;
fault_manifest.json.
++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
Estado atual do protótipo

Já estão implementados:

leitura CSV, Parquet e XLSX;
conversão EARFCN;
seleção espacial com KD-Tree;
COST-231 Hata;
UMa simplificado;
padrão horizontal e vertical de antena;
shadowing espacialmente correlacionado;
A1, A2, A3 e A4;
handover imediato;
cobertura mínima;
reentrada na rede;
ping-pong baseado em pontos e distância;
Missing Neighbor;
Handover Failure;
Target Degradado;
RRC Reconfiguration Failure;
RRC Setup Failure;
Attach Reject;
Service Request Failure;
congestionamento;
Low Throughput;
High Latency;
corrupção 1111;
ground truth;
fault manifest;
reprodutibilidade por seed.

A versão atual deve ser tratada como protótipo técnico validável, ainda não como simulador calibrado para uso produtivo. O próximo passo natural é executar o motor com uma pequena rota e uma base RAN reais, comparar o serving e o RSRP calculados e então calibrar potência de referência, shadowing e modelo de propagação.