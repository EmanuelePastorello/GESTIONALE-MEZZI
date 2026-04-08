#!/usr/bin/env python3
"""
config.py – Gestionale Mezzi
============================
Tutte le costanti di configurazione: token, sheet IDs e mappature colonne.
Modificare SOLO questo file per aggiornare IDs o aggiungere nuove colonne.
"""

import os

# ================================================================
# CONFIGURAZIONE GENERALE
# ================================================================
# In produzione imposta queste variabili d'ambiente sul server:
#   SMARTSHEET_TOKEN  → token API Smartsheet
#   PORT              → porta HTTP (assegnata automaticamente da Render/Railway/Fly)
#   ALLOWED_ORIGIN    → es. "https://gestionale.esterminal.com" (default: * per dev)
#
# In sviluppo locale i valori hardcoded di fallback funzionano senza env var.
# NON committare mai il token reale in chiaro in un repo pubblico.
# ----------------------------------------------------------------

SMARTSHEET_TOKEN = os.environ.get(
    "SMARTSHEET_TOKEN",
    "H88Gb71MCj59YCIEguMQftHN0EqvAMQOLF9SI"   # fallback dev-only
)

PORT = int(os.environ.get("PORT", "3001"))      # le piattaforme cloud impostano PORT

ALLOWED_ORIGIN = os.environ.get("ALLOWED_ORIGIN", "*")  # * = permissivo (ok per tool interno)

SMARTSHEET_BASE  = "https://api.smartsheet.com/2.0"

# Percorso assoluto dell'HTML: funziona indipendentemente dalla CWD
HTML_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gestionale_mezzi_app.html")

# TTL della cache in-memory per le GET (secondi). 0 = disabilitata.
CACHE_TTL_SECONDS = int(os.environ.get("CACHE_TTL_SECONDS", "60"))   # default 60s – bilancia freschezza e rate-limit Smartsheet


# ================================================================
# SHEET IDs
# ================================================================
MANUTENZIONI_SHEET_ID    = 8009085828943748
VEHICLES_SHEET_ID        = 4420417314836356
REVISIONI_SHEET_ID       = 8354087666929540
RIFORNIMENTI_SHEET_ID    = 6215919802994564
PERSONALE_SHEET_ID       = 6113184185274244
FORNITORI_SHEET_ID       = 8574647122481028
SERBATOI_SHEET_ID        = 2860725711097732
RICARICHE_SRB_SHEET_ID   = 4756160545509252
LETTURE_SRB_SHEET_ID     = 230367479943044
CONTATORI_SHEET_ID       = 5112525524782980


# ================================================================
# MANUTENZIONI – mappatura colonne
# ================================================================
COLUMNS = {
    "Titolo":                        8684250246451076,
    "ID Mezzo":                      521475921842052,
    "Nome Asset":                    5025075549212548,
    "Tipo Intervento":               2773275735527300,
    "Categoria":                     7276875362897796,
    "Status":                        1647375828684676,
    "Data Apertura":                 6150975456055172,
    "Data Chiusura":                 3899175642369924,
    "Ore Motore Apertura":           8402775269740420,
    "Ore Motore Chiusura":           1084425875263364,
    "Tempo Fermo (h)":               5588025502633860,
    "Tipo Esecutore":                3336225688948612,
    "Esecutore Interno":             7839825316319108,
    "Esecutore Esterno / Fornitore": 2210325782105988,
    "Parti Sostituite":              6713925409476484,
    "Condizione Parte":              4462125595791236,
    "Quantita Pezzi":                8965725223161732,
    "Costo Ricambio":                64079084687236,
    "Costo Manodopera":              4567678712057732,
    "Costo Totale":                  2315878898372484,
    "Note":                          3441778805215108,
    "Link Allegati Dropbox":         7945378432585604,
    "Responsabile":                  6819478525742980,
}
MANUT_READ_ONLY    = {"Titolo", "ID Manutenzione", "Tempo Fermo (h)", "Costo Totale", "Nome Asset"}
MANUT_DATE_COLS    = {"Data Apertura", "Data Chiusura"}
MANUT_CONTACT_COLS = {"Responsabile"}

MANUT_ID_TO_NAME = {v: k for k, v in COLUMNS.items()}
MANUT_ID_TO_NAME[490457995186052] = "ID Manutenzione"


# ================================================================
# VEHICLES – mappatura colonne (con supporto colonne dinamiche)
# ================================================================
VEHICLES_COLS = {
    "ID Mezzo":                      382469305307012,
    "Nome Asset":                    4886068932677508,
    "Status Mezzo":                  8123031164850052,
    "Marca":                         2634269118992260,
    "Modello":                       7137868746362756,
    "Tipologia Mezzo":               1508369212149636,
    "Tipo Energia":                  6011968839520132,
    "Anno Costruzione":              3760169025834884,
    "Seriale Telaio":                8263768653205380,
    "Seriale Motore":                945419258728324,
    "Tipologia Possesso":            5449018886098820,
    "Data Acquisto":                 3197219072413572,
    "Data Fine Contratto":           7700818699784068,
    "Giorni Scadenza Contratto":     8329387633315716,
    "Fornitore Riferimento":         2071319165570948,
    "Luogo":                         4323118979256196,
    "Sito":                          8826718606626692,
    "Consumo Di Targa (L/h)":        241731816951684,
    "Emissioni Di Targa (gCO2/h)":   4745331444322180,
    "Operatività Di Targa (h/anno)": 2493531630636932,
    "Portata (ton)":                 6997131258007428,
    "Interv. Man. Motore (h)":       1367631723794308,
    "Interv. Man. Sollevamento (h)": 5871231351164804,
    "Interv. Man. Movimento (h)":    3619431537479556,
    "Revisioni Scadute":             804681770372996,
    "Manutenzioni Scadute":          5308281397743492,
    "Note":                          3056481584058244,
    "Link Allegati Dropbox":         7560081211428740,
}
VEHICLES_DATE_COLS  = {"Data Acquisto", "Data Fine Contratto"}
VEHICLES_READ_ONLY  = {"Giorni Scadenza Contratto", "Manutenzioni Scadute", "Revisioni Scadute"}


# ================================================================
# REVISIONI / DOCUMENTI – mappatura colonne
# ================================================================
REVISIONI_COLS = {
    "Titolo":               8377525157007236,
    "ID Scadenza":          8076091794427780,
    "ID Mezzo":             1059175762530180,
    "Nome Asset":           5562775389900676,
    "Tipo Documento":       3310975576215428,
    "Nome Specifico":       7814575203585924,
    "Frequenza":            2185075669372804,
    "Data Emissione":       6688675296743300,
    "Data Scadenza":        4436875483058052,
    "Giorni alla Scadenza": 8940475110428548,
    "Status":               38828971954052,
    "Responsabile":         6794228413009796,
    "Note":                 1164728878796676,
    "Link Allegati Dropbox":5668328506167172,
}
REVISIONI_READ_ONLY    = {"Titolo", "ID Scadenza", "Giorni alla Scadenza", "Status"}
REVISIONI_DATE_COLS    = {"Data Emissione", "Data Scadenza"}
REVISIONI_CONTACT_COLS = {"Responsabile"}
REVISIONI_ID_TO_NAME   = {v: k for k, v in REVISIONI_COLS.items()}


# ================================================================
# RIFORNIMENTI – mappatura colonne
# ================================================================
RIFORNIMENTI_COLS = {
    "ID Rifornimento":                      7252194333331332,   # auto-number
    "Titolo":                               8337822479323012,   # primary (hidden)
    "ID Mezzo":                             1019473084845956,
    "Nome Asset":                           5523072712216452,   # formula
    "ID Contatore":                         3271272898531204,   # formula
    "Data":                                 7774872525901700,
    "Tipo Energia":                         2145372991688580,   # formula
    "Serbatoio / Fornitore":                6648972619059076,
    "Quantità":                             4397172805373828,
    "Unità":                                8900772432744324,
    "Ore Motore":                           104679410536324,
    "Km Percorsi":                          4608279037906820,
    "Finalità Uso":                         2356479224221572,
    "Conformità Doganale":                  6860078851592068,   # formula
    "Operatore":                            1230579317378948,
    "Consumo Istantaneo (L/h)":             3482379131064196,
    "Co2 periodo (Kg)":                     1813345855639428,   # formula
    "Co2 per ora":                          6601572965715844,
    "Scostamento Consumo Da Costruttore":   8616219315048324,
    "Scostamento Emissioni da Costruttore": 4400952384982916,
    "Note":                                 667629363957636,
}
RIFORNIMENTI_READ_ONLY    = {
    "ID Rifornimento", "Titolo", "Nome Asset",
    "ID Contatore", "Tipo Energia", "Conformità Doganale",
    "Consumo Istantaneo (L/h)", "Co2 periodo (Kg)", "Co2 per ora",
    "Scostamento Consumo Da Costruttore", "Scostamento Emissioni da Costruttore",
}
RIFORNIMENTI_DATE_COLS    = {"Data"}
RIFORNIMENTI_CONTACT_COLS = {"Operatore"}
RIFORNIMENTI_ID_TO_NAME   = {v: k for k, v in RIFORNIMENTI_COLS.items()}


# ================================================================
# PERSONALE – mappatura colonne
# ================================================================
PERSONALE_EMAIL_COL = 1195326225813380   # usato per login lookup
PERSONALE_NOME_COL  = 6824825760026500   # usato per login lookup

PERSONALE_COLS = {
    "ID Tecnico":                       2321226132656004,
    "Nome Completo":                    6824825760026500,
    "Email":                            1195326225813380,
    "Telefono":                         5698925853183876,
    "Tipo Personale":                   3447126039498628,
    "Ruolo":                            7950725666869124,
    "Sito":                             632376272392068,
    "Data Assunzione":                  5135975899762564,
    "Attivo":                           2884176086077316,
    "Abilitazione PES/PAV":             7387775713447812,
    "Scadenza PES/PAV":                 1758276179234692,
    "Abilitazione Lavori Quota":        6261875806605188,
    "Scadenza Lavori Quota":            4010075992919940,
    "Abilitazione Gru":                 8513675620290436,
    "Scadenza Gru":                     350901295681412,
    "Abilitazione Antincendio":         4854500923051908,
    "Scadenza Antincendio":             2602701109366660,
    "Abilitazione Primo Soccorso":      7106300736737156,
    "Scadenza Primo Soccorso":          1476801202524036,
    "Status Abilitazioni":              5980400829894532,
    "Note":                             3728601016209284,
    "Giorni alla Scadenza Abilitazione":8802765574016900,
}
PERSONALE_READ_ONLY = {"Giorni alla Scadenza Abilitazione", "Status Abilitazioni"}
PERSONALE_DATE_COLS = {
    "Data Assunzione",
    "Scadenza PES/PAV", "Scadenza Lavori Quota", "Scadenza Gru",
    "Scadenza Antincendio", "Scadenza Primo Soccorso",
}
PERSONALE_ID_TO_NAME = {v: k for k, v in PERSONALE_COLS.items()}


# ================================================================
# FORNITORI – mappatura colonne
# ================================================================
FORNITORI_COLS = {
    "Nome Fornitore":                    8975405005705092,
    "Tipo Fornitura":                    20982309097348,
    "Certificazione ISO 14001 Scadenza": 4524581936467844,
    "Certificazione ISO 9001 Scadenza":  2272782122782596,
    "Certificazioni Scadute":            930309328899972,
    "Score ESG (0-100)":                 6776381750153092,
    "Paese Origine":                     1146882215939972,
    "Email":                             5650481843310468,
    "Telefono":                          3398682029625220,
    "Note":                              7902281656995716,
}
FORNITORI_READ_ONLY = {"Certificazioni Scadute", "Score ESG (0-100)"}
FORNITORI_DATE_COLS = {
    "Certificazione ISO 14001 Scadenza",
    "Certificazione ISO 9001 Scadenza",
}
FORNITORI_ID_TO_NAME = {v: k for k, v in FORNITORI_COLS.items()}


# ================================================================
# SERBATOI – mappatura colonne
# ================================================================
SERBATOI_COLS = {
    "ID Serbatoio":               3442607733903236,
    "Nome Serbatoio":             7946207361273732,
    "Tipo Carburante":            627857966796676,
    "Capacità Max (L)":           5131457594167172,
    "Livello Attuale (L)":        2879657780481924,
    "Livello Minimo Soglia (L)":  7383257407852420,
    "Sotto Soglia":               3250550956396420,
    "Luogo":                      6257357501009796,
    "Sito":                       4005557687324548,
    "Data Ultima Verifica":       8509157314695044,
    "Data Scadenza Verifica":     346382990086020,
    "Codice Fiscale Doganale":    2598182803771268,
    "Note Doganali":              7101782431141764,
}
SERBATOI_READ_ONLY = {"Sotto Soglia"}
SERBATOI_DATE_COLS = {"Data Ultima Verifica", "Data Scadenza Verifica"}
SERBATOI_ID_TO_NAME = {v: k for k, v in SERBATOI_COLS.items()}


# ================================================================
# RICARICHE SERBATOI – mappatura colonne
# ================================================================
RICARICHE_SRB_COLS = {
    "ID Ricarica":            6807536637611908,
    "ID Ricarica (interno)":  5117948177190788,
    "Nome Serbatoio":         2866148363505540,
    "Data":                   7369747990876036,
    "Quantita Immessa (L)":   1740248456662916,
    "Fornitore":              6243848084033412,
    "Numero DDT":             3992048270348164,
    "Operatore":              8495647897718660,
    "Note":                   332873573109636,
}
RICARICHE_SRB_READ_ONLY    = {"ID Ricarica", "ID Ricarica (interno)"}
RICARICHE_SRB_DATE_COLS    = {"Data"}
RICARICHE_SRB_CONTACT_COLS = {"Operatore"}
RICARICHE_SRB_ID_TO_NAME   = {v: k for k, v in RICARICHE_SRB_COLS.items()}


# ================================================================
# LETTURE SERBATOI – mappatura colonne
# ================================================================
LETTURE_SRB_COLS = {
    "ID Lettura":                   7661532633927556,
    "Row Number":                   1367084249681796,
    "ID Rifornimento":              2032033099714436,
    "Nome Serbatoio":               6535632727084932,
    "Data":                         4283832913399684,
    "Quantità Erogata":             8787432540770180,
    "Unità":                        202445751095172,
    "Tipo Lettura":                 765395704516484,
    "Costo Ricarica":               3754945171197828,
    "Livello Prima (L)":            4706045378465668,
    "Livello Dopo Calcolato (L)":   2454245564780420,
    "Livello Fisico Rilevato (L)":  6957845192150916,
    "Scarto (L)":                   1328345657937796,
    "Scarto (%)":                   5831945285308292,
    "Alert Anomalia":               3580145471623044,
    "Operatore":                    8083745098993540,
    "Fornitore":                    970034379001732,
    "Numero DDT":                   5473634006372228,
}
LETTURE_SRB_READ_ONLY    = {"Row Number", "Livello Prima (L)", "Livello Dopo Calcolato (L)"}
LETTURE_SRB_DATE_COLS    = {"Data"}
LETTURE_SRB_CONTACT_COLS = {"Operatore"}
LETTURE_SRB_ID_TO_NAME   = {v: k for k, v in LETTURE_SRB_COLS.items()}


# ================================================================
# CONTATORI – mappatura colonne
# ================================================================
CONTATORI_COLS = {
    "ID Contatore":                    803779827240836,
    "ID Mezzo":                        5307379454611332,
    "Nome Asset":                      3055579640926084,
    "Marca/Modello":                   7559179268296580,
    "Matricola":                       1929679734083460,
    "Status":                          5025904477900676,
    "Data Installazione":              4181479547768708,
    "Inizio Validità Fiscale":         8685079175139204,
    "Data Dismissione":                522304850530180,
    "Tipo Misura":                     2774104664215428,
    "Fattore Conversione CO2":         7277704291585924,
    "Certificato Metrologico Scadenza":1648204757372804,
    "Ente Verificatore":               6151804384743300,
    "Link Allegati Dropbox":           3900004571058052,
}
CONTATORI_READ_ONLY = {"Nome Asset"}
CONTATORI_DATE_COLS = {
    "Data Installazione", "Inizio Validità Fiscale",
    "Data Dismissione", "Certificato Metrologico Scadenza",
}
CONTATORI_ID_TO_NAME = {v: k for k, v in CONTATORI_COLS.items()}


# ================================================================
# RICAMBI / PARTI – mappatura colonne  (foglio: Ricambi_Parti)
# ================================================================
RICAMBI_SHEET_ID = 7610031827537796

RICAMBI_COLS = {
    "Titolo":                          5488661434240900,  # primary nascosta – auto = Nome Parte
    "ID Ricambio":                     953350477877124,   # AUTO_NUMBER RC-xxxx – sola lettura
    "Nome Parte":                      3236861620555652,
    "Categoria":                       7740461247926148,
    "Fornitore":                       2110961713713028,
    "Codice Fornitore":                7155093721091972,  # aggiunta 2026-04-07
    "Unità Misura":                    4362761527398276,
    "Materiale":                       8866361154768772,
    "Smaltimento":                     281374365093764,
    "Costo Unitario Riferimento (€)":  4784973992464260,
    "Responsabile":                    2733392677605252,  # CONTACT_LIST / CREATED_BY – sola lettura
    "Note":                            2533174178779012,
}
# Responsabile è CREATED_BY: Smartsheet la auto-compila, non si può scrivere via API
RICAMBI_READ_ONLY    = {"ID Ricambio", "Titolo", "Responsabile"}
RICAMBI_CONTACT_COLS = set()   # nessuna colonna contatto scrivibile
RICAMBI_ID_TO_NAME   = {v: k for k, v in RICAMBI_COLS.items()}


# ================================================================
# SPOSTAMENTI – mappatura colonne  (foglio: Spostamenti)
# ================================================================
SPOSTAMENTI_SHEET_ID = 8924016942206852

SPOSTAMENTI_COLS = {
    "Titolo":             628759909928836,   # primary nascosta – auto = ID Mezzo + data
    "ID Spostamento":     8523133540929412,  # AUTO_NUMBER SPO-xxxx – sola lettura
    "ID Mezzo":           5132359537299332,
    "Nome Asset":         2880559723614084,  # formula Smartsheet – sola lettura
    "Sito Origine":       7384159350984580,  # PICKLIST
    "Luogo Destinazione": 3975432115621764,  # PICKLIST
    "Sito Destinazione":  1754659816771460,  # PICKLIST
    "Data Partenza":      6258259444141956,  # DATE
    "Data Arrivo":        4006459630456708,  # DATE
    "Motivazione":        8510059257827204,  # PICKLIST
    "Responsabile":       347284933218180,   # CONTACT_LIST – scrivibile
    "Note":               4850884560588676,
}
# Nome Asset è formula Smartsheet (auto da ID Mezzo), non si scrive via API
SPOSTAMENTI_READ_ONLY    = {"ID Spostamento", "Titolo", "Nome Asset"}
SPOSTAMENTI_CONTACT_COLS = {"Responsabile"}
SPOSTAMENTI_DATE_COLS    = {"Data Partenza", "Data Arrivo"}
SPOSTAMENTI_ID_TO_NAME   = {v: k for k, v in SPOSTAMENTI_COLS.items()}


# ================================================================
# SPECIFICHE TECNICHE – mappatura colonne  (foglio: Specifiche Tecniche)
# ================================================================
SPEC_TECNICHE_SHEET_ID = 8358749585493892

SPEC_TECNICHE_COLS = {
    "Colonna principale": 8087425785302916,   # hidden primary – auto
    "ID Mezzo":           769076390825860,
    "Nome Asset":         5272676018196356,    # formula – sola lettura
    "Tipologia Mezzo":    3020876204511108,    # formula – sola lettura
    "Nome Specifica":     7524475831881604,
    "Valore":             1894976297668484,
    "Unità Misura":       4694161531113348,
    "Categoria":          2442361717428100,    # PICKLIST
    "Fonte":              6945961344798596,    # PICKLIST
    "Note":               1316461810585476,
}
# Nome Asset e Tipologia Mezzo sono formule Smartsheet: non si scrivono via API
SPEC_TECNICHE_READ_ONLY  = {"Colonna principale", "Nome Asset", "Tipologia Mezzo"}
SPEC_TECNICHE_ID_TO_NAME = {v: k for k, v in SPEC_TECNICHE_COLS.items()}

# Valori PICKLIST (usati nel frontend per i select)
SPEC_TECNICHE_CATEGORIE = ["Performance", "Strutturale", "Idraulico", "Elettrico", "Sicurezza"]
SPEC_TECNICHE_FONTI     = ["Costruttore", "Targa", "Misurata", "Stimata"]
