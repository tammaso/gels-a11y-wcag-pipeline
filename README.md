# gels-a11y-wcag-pipeline

Pipeline per **rilevare in automatico errori di accessibilità** nelle pagine web, rispetto ai
criteri **WCAG 2.2 di livello A e AA**, collegando ogni errore alla clausola corrispondente
della **EN 301 549**.

Funziona sia **prima della pubblicazione** (file HTML locali, cartelle di progetto) sia
**dopo** (URL pubblicati, sitemap, elenchi di indirizzi).

> **Cosa non fa.** Non certifica la conformità. Il controllo automatico trova solo una parte
> delle non conformità: una pagina senza errori rilevati non è per questo conforme. Lo dicono
> anche il W3C ([Evaluating Web Accessibility](https://www.w3.org/WAI/test-evaluate/)) e la
> metodologia UE di monitoraggio ([Decisione (UE) 2018/1524](https://eur-lex.europa.eu/eli/dec_impl/2018/1524)),
> che distingue il monitoraggio semplificato (automatico, per rilevare non conformità) da
> quello approfondito (per verificare la conformità).

## Riferimenti

| Riferimento | Ruolo nella pipeline |
|---|---|
| [WCAG 2.2](https://www.w3.org/TR/WCAG22/), livelli A e AA (55 criteri) | riferimento tecnico dei controlli |
| [EN 301 549 v3.2.1](https://www.etsi.org/deliver/etsi_en/301500_301599/301549/03.02.01_60/en_301549v030201p.pdf) (basata su WCAG 2.1) | riferimento di legge oggi (norma armonizzata per WAD ed EAA; Linee guida AgID) |
| [EN 301 549 v4.1.1](https://www.etsi.org/deliver/etsi_en/301500_301599/301549/04.01.01_60/en_301549v040101p.pdf) (basata su WCAG 2.2) | pubblicata a settembre 2026, non ancora citata nella Gazzetta ufficiale UE |

Ogni errore riporta la clausola della v3.2.1 (per esempio 1.1.1 → 9.1.1.1). I sei criteri
nuovi di WCAG 2.2 (2.4.11, 2.5.7, 2.5.8, 3.2.6, 3.3.7, 3.3.8) non hanno una clausola nella
v3.2.1: i loro errori sono segnalati come **"WCAG 2.2, non ancora obbligatorio"**.
Il criterio 4.1.1 (Parsing) è escluso: è obsoleto in WCAG 2.2 e il W3C lo considera sempre
soddisfatto per HTML ([WCAG 2 FAQ](https://www.w3.org/WAI/standards-guidelines/wcag/faq/)).

## Le tre fasce di criteri

Il catalogo (`src/a11y_pipeline/data/catalog.yaml`) classifica i 55 criteri in base alle
[regole ACT](https://www.w3.org/WAI/standards-guidelines/act/rules/) del W3C e alle loro
[implementazioni negli strumenti automatici](https://www.w3.org/WAI/standards-guidelines/act/implementations/)
(situazione di novembre 2026; la classificazione è di questo progetto, non del W3C).

| Fascia | Criteri | Significato | Stato nel report se non ci sono rilevazioni |
|---|---|---|---|
| 1 | 15 | regole ACT implementate in modo coerente da strumenti automatici (solo alcuni aspetti del criterio) | nessun errore rilevato, se uno dei motori usati controlla il criterio; altrimenti verifica manuale necessaria |
| 2 | 16 | regole ACT che richiedono giudizio umano o euristiche | verifica manuale necessaria |
| 3 | 24 | nessuna regola ACT | non verificabile in automatico |

Se un motore segnala qualcosa su un criterio, lo stato diventa **errori rilevati** o
**da verificare**, qualunque sia la fascia.

Un criterio di fascia 1 risulta "nessun errore rilevato" solo se uno dei motori usati lo
controlla davvero. Con il solo axe-core due criteri restano "verifica manuale necessaria":
1.3.4 Orientation (la regola axe è sperimentale, si attiva con
`--enable-rule css-orientation-lock`) e 1.4.10 Reflow (si controlla alla larghezza 320: con un
file Excel c'è sempre, altrimenti si aggiunge con `--reflow`).

## Installazione

Servono Python 3.10+ e Node.js 18+ (solo per scaricare i motori JavaScript con versione fissata).

```bash
npm ci                                   # axe-core, versione fissata in package-lock.json
pip install -e ".[dev]"                  # pipeline + pytest
python -m playwright install chromium    # browser usato per i controlli
```

## Uso

```bash
# Una pagina pubblicata
a11y-check https://www.esempio.it/pagina.html

# Prima della pubblicazione: un file o un'intera cartella di HTML
a11y-check ./progetto/index.html
a11y-check ./progetto/

# Molte pagine: elenco .txt/.csv (un URL o percorso per riga) oppure sitemap
a11y-check pagine.txt
a11y-check https://www.esempio.it/sitemap.xml

# Schermo da smartphone, chiudendo prima il banner dei cookie
a11y-check https://www.esempio.it/ --viewport 320x640 --click "#accetta-cookie"

# Pagine interattive: controlla più stati (accordion aperti, finestre modali...)
a11y-check pagina.html --scenario examples/scenario_esempio.py

# Pagine protette da login: salva la sessione una volta, poi riusala
python -m playwright codegen --save-storage=storage-state.json https://piattaforma.esempio.it/login
a11y-check https://piattaforma.esempio.it/area-riservata --storage-state storage-state.json
```

Il file `storage-state.json` contiene la sessione di login: non va mai messo nella repository
(è già escluso da `.gitignore`).

### Ingresso da Excel

L'ingresso principale della catena di analisi (`docs/catena.md`, §3) è un file Excel con una
riga per oggetto: l'URL e la categoria.

```bash
a11y-check oggetti.xlsx
a11y-check oggetti.xlsx --foglio "SS1 Arte" --colonna-url "Link" --colonna-categoria "Tipo"
a11y-check oggetti.xlsx --esplora
```

- **Foglio:** quello indicato con `--foglio`, altrimenti il primo. I fogli di servizio della
  catena (`template_verificati`) non si leggono mai.
- **Colonne:** si riconoscono dall'intestazione, senza distinguere maiuscole, minuscole, spazi e
  trattini bassi. URL: `url`, `link`, `collegamento`, `indirizzo`. Categoria: `categoria`,
  `tipo_oggetto`, `tipo oggetto`, `tipo`. L'intestazione può stare in una qualunque delle prime
  10 righe. Se una delle due colonne manca, la consolle si ferma (codice di uscita 2) e dice
  quale.
- **Identificativo:** ogni oggetto è identificato da foglio e riga di Excel
  (`input_id`, per esempio `SS1 Arte!93`), riportato nei risultati.
- **Celle:** se la cella ha un collegamento ipertestuale (anche con la formula `HYPERLINK`),
  l'URL è la destinazione, non il testo mostrato. Le formule valgono per il loro risultato.
- **Righe:** le righe vuote si ignorano. Le righe senza URL ma con la categoria restano nel report
  con esito `url_assente`, gli URL non http(s) con `url_non_valido`. Le righe nascoste o filtrate
  si analizzano comunque. Lo stesso URL in più righe si analizza una volta sola.
- **Un oggetto alla volta:** ogni URL si analizza a sé. Con `--esplora` ogni oggetto ha il suo
  ambito e i suoi limiti (`--max-pagine`, `--max-stati`, `--max-azioni` valgono per oggetto).
- Il file Excel non viene mai modificato. Va indicato da solo, senza altri indirizzi.

Con un file Excel la consolle prova più larghezze nello stesso lancio (vedi "Più larghezze in
un lancio") e scrive una cartella di risultati per gli anelli successivi della catena (vedi
"Risultati"). Nel report HTML c'è una sezione "File Excel" con le righe che hanno un problema
(senza URL, URL non valido, non raggiungibile, file non HTML, errore).

### File non HTML e pagine che non si aprono

Per ogni indirizzo la consolle chiede prima al server il tipo di contenuto (richiesta HEAD).
Video, audio, PDF, immagini e gli altri file che non sono pagine HTML non vengono aperti né
controllati: il report riporta tipo, stato HTTP e dimensione, perché vanno analizzati a parte.
Se il server non risponde alla richiesta HEAD, decide la risposta del browser.

Una pagina che risponde con un errore HTTP (4xx o 5xx) non viene controllata: risulta "non
raggiungibile", come quelle che non si aprono per un errore di rete, e non ferma le altre.

### Esplorazione automatica

Con `--esplora` non serve elencare pagine e stati: la pipeline li trova da sola.

```bash
a11y-check https://www.esempio.it/demo/index.html --esplora
a11y-check https://www.esempio.it/demo/index.html --esplora --max-stati 300 --non-cliccare "#logout"
```

Partendo dagli indirizzi indicati:

1. segue i collegamenti che restano nell'**ambito** (per default la cartella dell'indirizzo di
   partenza, oppure i prefissi dati con `--ambito`), comprese le "pagine" delle applicazioni a
   pagina singola (`#/...`);
2. in ogni pagina clicca i comandi visibili: pulsanti, menu, schede, caselle, collegamenti che
   fanno da pulsanti e anche gli elementi cliccabili senza ruolo (riconosciuti dal cursore a mano);
3. se dopo un clic compare contenuto nuovo, controlla la pagina in quello stato;
4. da uno stato nuovo prova solo i comandi comparsi con l'ultimo clic (per esempio quelli dentro
   un menu o una finestra appena aperti), fino a `--profondita` clic (default 2).

Per non provare tutte le combinazioni: un contenuto già controllato non viene ricontrollato, un
comando identico già provato su un'altra pagina (per esempio il menu dell'intestazione) non
viene ripetuto, e nella stessa pagina un comando con lo stesso nome si prova una volta sola (per
esempio i segnaposti di una mappa che ricompaiono dopo ogni clic).

Per arrivare a uno stato, l'esplorazione riapre la pagina e ripete i clic, ciascuno allo stesso
momento dal caricamento della prima volta: molte pagine cambiano da sole nei primi secondi
(animazioni iniziali) e lo stato raggiunto dipende da quando si clicca. A ogni riapertura
ripristina lo stato salvato dal sito nel browser (localStorage e sessionStorage) com'era alla
prima apertura: così una preferenza attivata con un clic (per esempio "Tutto maiuscolo") vale
solo nello stato in cui la si attiva. I cookie non vengono toccati, per non perdere login e
consenso. Se dopo la riapertura un comando è nascosto per un po' (per esempio i segnaposti di
una mappa ancora in movimento), l'esplorazione aspetta fino a 5 secondi.

Gli elementi che non stanno mai fermi (segnaposti su mappe animate) ricevono un clic simulato,
come l'attivazione da tastiera; nel report il passo lo dice. Gli elementi coperti da altro
contenuto restano "non cliccabili".

**Regole di sicurezza.** L'esplorazione non invia moduli, non clicca comandi con nomi a rischio
(esci, elimina, cancella, acquista, paga, invia, stampa, scarica...), non segue collegamenti fuori
dall'ambito e chiude le finestre che si aprono. Altri elementi da non toccare si indicano con
`--non-cliccare SELETTORE` (selettore CSS, ripetibile).

**Limiti** (in tutto; con un file Excel, per ogni oggetto): `--max-pagine` (30), `--max-stati`
(150), `--max-azioni` (300 comandi provati). Se l'esplorazione si ferma per un limite, il report
lo dice.

**Copertura.** Il report ha una sezione "Esplorazione automatica" con l'ambito, le pagine trovate
ma non controllate, i documenti non HTML collegati (PDF, Word...) da controllare a parte e i
collegamenti esterni. Per ogni pagina c'è l'elenco dei comandi, con la sequenza di clic e l'esito:
controllato, nessun contenuto nuovo, contenuto già controllato, escluso, non cliccabile...
Serve a sapere dove guardare nella verifica manuale: l'esplorazione non può garantire di aver
visto tutto (vedi "Limiti noti").

### Controllo a 320 px (Reflow, criterio 1.4.10)

Nessuna regola di axe-core misura il Reflow: lo fa la misura **R1** (vedi "Misure di
responsività, usabilità e tecnologia") alla larghezza `320`, cioè **320×640 px** (`docs/catena.md`, §4). La
pagina si riapre già stretta, perché molti script leggono la larghezza solo all'avvio. Con un
file Excel la larghezza 320 c'è sempre; con gli altri ingressi la aggiunge `--reflow`:

```bash
a11y-check https://www.esempio.it/demo/index.html --reflow
a11y-check https://www.esempio.it/demo/index.html --larghezze 1280,320   # anche axe a 320
```

| Cosa trova a 320 px | Esito |
|---|---|
| la pagina scorre in orizzontale: elementi che la allargano | **errore** |
| la pagina scorre per un'immagine, una carta, un video, una tabella, un iframe o una linea del tempo | **da verificare**: il criterio esclude i contenuti che hanno bisogno di due dimensioni |
| la pagina non scorre ma un elemento esce dal bordo e resta tagliato | **da verificare**: una parte del contenuto potrebbe non essere raggiungibile |

Gli errori compaiono nel report con il motore `misure`. Per ogni elemento il report indica la
posizione e la larghezza a 320 px, per trovare la causa. Sotto i 2 px di differenza non è
scorrimento (arrotondamenti). Gli elementi fissi (`position: fixed`) e quelli tagliati dal loro
contenitore non contano. I componenti che scorrono al loro interno (tabelle, linee del tempo,
caroselli) non sono errori: li conta la misura R2.

A 320 px si controlla lo stato iniziale; gli stati aperti con `--esplora` o con uno scenario si
controllano alla larghezza di base. Per esplorare direttamente a 320 px:
`--viewport 320x640 --esplora`. Il controllo misura soltanto: sovrapposizioni, testi tagliati e
leggibilità a 320 px vanno guardati a mano.

### Più larghezze in un lancio

Un solo lancio prova più larghezze della finestra (`docs/catena.md`, §4):

| nome | dimensione | perché |
|---|---|---|
| `320` | 320×640 | WCAG 1.4.10 Reflow |
| `375` | 375×812 | telefono |
| `768` | 768×1024 | tablet verticale |
| `1024` | 1024×768 | tablet orizzontale, PC piccoli |
| `1280` | 1280×800 | PC |
| `1920` | 1920×1080 | LIM, proiettori, schermi grandi |
| `812h` | 812×375 | telefono in orizzontale |

```bash
a11y-check oggetti.xlsx                                  # tutte; axe a 1280 e 320
a11y-check pagina.html --larghezze 1280,320              # anche fuori dalla catena
a11y-check oggetti.xlsx --larghezze 320,1280 --larghezze-axe 320,375,1280
```

- Le pagine si aprono e si esplorano (stati, `--esplora`, `--scenario`) alla larghezza di
  `--viewport`, per default 1280×800. A ogni altra larghezza la pagina si riapre già della
  dimensione giusta, perché molti script leggono la larghezza solo all'avvio, e si controlla
  lo stato iniziale, dall'inizio della pagina.
- axe-core gira per default solo a 1280 e 320, per non moltiplicare i tempi (`--larghezze-axe`
  per cambiarle). Le altre larghezze servono alle misure di responsività: una larghezza a cui
  non c'è niente da eseguire non si apre nemmeno.
- Con un file Excel il default è `tutte`; con gli altri ingressi solo la larghezza di
  `--viewport`, come prima.
- Nei risultati ogni errore riporta le larghezze a cui compare.

### Misure di responsività, usabilità e tecnologia

Oltre agli errori WCAG la consolle misura come si comporta la pagina alle varie larghezze
(`docs/catena.md`, §6). Una misura non è un errore WCAG: è un'indicazione per il restyling, con
esito `ok`, `oltre_soglia`, `da_verificare`, `indizio` (solo tecnologia) o `non_misurabile`
(con il motivo). Le soglie segnate "proposta" nel §6 sono da tarare sui primi lanci reali.

| id | misura | dove | esito |
|---|---|---|---|
| R1 | `scorrimento_orizzontale_pagina`: di quanti px la pagina è più larga della finestra | ogni larghezza | `ok` fino a 2 px; a 320 è anche il controllo del criterio 1.4.10 |
| R2 | `scorrimenti_interni`: componenti che scorrono in orizzontale al loro interno, classificati in tabelle, componenti orizzontali (timeline, carousel, slider, swiper, slick, map, mappa) e non classificati | ogni larghezza | `ok` se sono tutti classificati, altrimenti `da_verificare` |
| R3 | `elementi_fuori_schermo`: elementi visibili tagliati dal bordo della finestra | ogni larghezza | `ok` se nessuno, altrimenti `da_verificare` |
| R4a | `corpo_testo`: dimensione del testo, mediana pesata sui caratteri | 320, 375, 1920 | `ok` da 16 px |
| R4b | `lunghezza_righe`: caratteri per riga dei blocchi di testo (≥ 200 caratteri) | 1280, 1920 | `ok` tra 45 e 90 |
| R5 | `dimensione_comandi`: comandi sotto 24×24 px (in dettaglio anche sotto 44×44), esclusi i link nel testo (collegato a 2.5.8) | 320, 375, 768 | `ok` se nessuno |
| R6a | `immagini_ingrandite`: immagini ingrandite più di 1,3 volte o con il lato maggiore sotto 450 px | 375, 1280, 1920 | `ok` se nessuna |
| R6b | `immagini_deformate`: deformazione delle proporzioni, in % | ogni larghezza | `ok` fino al 5 % |
| R6c | `media_non_adattivi`: video, iframe, object, embed, canvas più larghi della finestra | 320, 375 | `ok` se nessuno |
| R7a | `contenuti_al_passaggio_mouse`: regole CSS `:hover` che fanno comparire un altro elemento ed elementi con ascoltatori `mouseover`/`mouseenter`, se non si attivano anche con il focus (collegato a 1.4.13) | 1280 | `ok` se nessuno, altrimenti `da_verificare` |
| R7b | `trascinamenti`: `draggable=true`, ascoltatori `dragstart`, `touchstart`, `pointerdown`/`mousedown` con `mousemove` (collegato a 2.5.7) | 1280 | `ok` se nessuno, altrimenti `da_verificare` |
| R8 | `copertura_elementi_fissi`: quota della finestra coperta da elementi fissi e sticky | 812h, 375 | `ok` fino al 30 % |
| R9 | `larghezza_contenuto_schermi_grandi`: larghezza del blocco principale / finestra | 1920 | indicazione (sempre `ok`) |
| R10 | `meta_viewport`: assente, larghezza fissa, zoom bloccato (collegato a 1.4.4) | una volta, alla base | `ok` con `width=device-width` e zoom libero |
| U1 | `risorse_mancanti`: immagini, script, fogli di stile, audio e video con risposta 4xx/5xx | alla base, in ogni stato | `ok` se nessuna |
| U2 | `errori_script`: eccezioni JavaScript e messaggi di errore della console | alla base, in ogni stato | `ok` se nessuno (solo un'indicazione) |
| U3 | `avvio_automatico`: audio o video che suonano da soli 3 s dopo il caricamento (collegato a 1.4.2) | una volta, alla base | `ok` se nessuno |
| U4 | `comandi_solo_icona`: comandi senza testo visibile, anche con un nome accessibile | alla base, in ogni stato | indicazione (sempre `ok`) |
| U5 | `chiusura_con_esc`: la finestra aperta da un comando (dialog, `aria-modal`, nuovo elemento fisso oltre il 30 % della finestra) si chiude con Esc? | solo negli stati di `--esplora`, alla base | `ok` se si chiude |
| U6 | `peso_pagina`: byte scaricati, con la ripartizione per tipo | una volta, alla base | soglia da decidere (sempre `ok`) |
| U7 | `tempo_caricamento`: Largest Contentful Paint, in ms | una volta, alla base | `ok` fino a 2500 ms |
| U8 | `plugin`: object, embed, applet, file .swf | alla base, in ogni stato | `ok` se nessuno |
| U9 | `finestre_esterne`: collegamenti con `target=_blank` e chiamate a `window.open` | alla base, in ogni stato | indicazione (sempre `ok`) |
| U10 | `giustificato_senza_sillabazione`: blocchi di testo giustificati senza `hyphens: auto` | alla base, in ogni stato | `ok` se nessuno |
| T1 | `caratteri_usati`: famiglie di caratteri effettive, web o di sistema | una volta, alla base | sempre `indizio` |
| T2 | `contenitore_larghezza_fissa`: blocco principale largo uguale a 1280 e 1920, tra 760 e 1030 px | 1280 e 1920 (si riporta alla seconda) | `indizio` o `ok` |
| T3 | `tabelle_di_impaginazione` | una volta, alla base | `indizio` o `ok` |
| T4 | `gif_animate`: GIF con più di un fotogramma (e quelle che non si sono potute controllare) | una volta, alla base | `indizio` o `ok` |
| T5 | `elementi_html_superati`: font, center, marquee... e bgcolor, align su body e tabelle | una volta, alla base | `indizio` o `ok` |
| T6 | `pulsanti_immagine`: input type=image, link e pulsanti fatti solo di un'immagine con alt | una volta, alla base | `indizio` o `ok` |

Definizioni, metodi e soglie stanno in `src/a11y_pipeline/data/misure.yaml`: si cambiano senza
toccare il codice. U1 e U2 riportano in ogni stato solo le risorse e gli errori nuovi. Le
misure finiscono in `misure.csv` e nel dettaglio degli oggetti; fuori dalla catena, in
`report.json` (`measures` di ogni pagina). Il report HTML non le mostra.

- **Tempi.** U3, U6 e U7 si misurano dopo almeno 3 s dal caricamento e, per il peso, quando
  per 1 s non parte né finisce nessuna richiesta (al massimo 10 s): ogni oggetto richiede
  qualche secondo in più.
- **Cache.** La cache del browser è disattivata (CDP di Chrome) su tutte le pagine aperte: peso
  e tempi sono quelli di una prima visita e non dipendono dagli oggetti controllati prima.
- **Avvio automatico.** Il browser si apre con `--autoplay-policy=no-user-gesture-required`:
  audio e video possono partire da soli con l'audio attivo, come per chi ha già visitato il
  sito; senza, Chrome li bloccherebbe e U3 non li vedrebbe mai.
- **Esc.** U5 preme Esc, quindi cambia lo stato della pagina: gira solo con l'esplorazione
  automatica, per ultima, e l'esplorazione riapre la pagina e ripete i clic prima del comando
  successivo. Con uno scenario scritto a mano (`--scenario`) non gira.
- **Ascoltatori.** R7a e R7b leggono gli ascoltatori di eventi con il protocollo CDP di Chrome;
  R7, U1 e U2 riportano in ogni stato solo gli elementi nuovi.
- **Immagini.** Le misure sulle immagini attendono che siano caricate (al massimo 5 s, più un
  margine di 200 ms); quelle con `loading=lazy` fuori dallo schermo non si aspettano.

### Impronta del modello

Ogni oggetto HTML riceve un'impronta del modello con cui è costruito (`docs/catena.md`, §7),
che servirà a riconoscere gli oggetti della stessa serie: fogli di stile e script dello stesso
sito (solo il percorso, senza numeri di versione né hash nei nomi; quelli nella cartella della
pagina relativi, come `./css/stile.css`), librerie con la versione (jQuery 1.8.3...), generatore
(`meta name="generator"` o i segni di Articulate, iSpring, Adobe Animate, H5P...), struttura
(coppie genitore>figlio fino a 6 livelli sotto body) e due hash per il confronto rapido. Si
calcola nello stato iniziale, alla larghezza di base: nel dettaglio degli oggetti è `impronta`,
in `report.json` è `fingerprint`.

### Confronto con il registro delle serie

Con un file Excel, `--serie PERCORSO` confronta l'impronta di ogni oggetto con il registro delle
serie dell'anno scolastico (`docs/catena.md`, §7). Il registro lo scrivono gli anelli successivi
della catena; la consolle lo legge soltanto. Un registro sbagliato ferma il lancio prima di
aprire il browser.

```bash
a11y-check oggetti.xlsx --serie registri/2026-27/serie.yaml
```

```yaml
anno: "2026-27"
serie:
  - id: S01
    nome: "Linee del tempo - Avventure nell'arte"
    categoria: "Linee del tempo"
    oggetto_riferimento:
      input_id: "SS1 Arte!93"
      url: "https://..."
      dettaglio: "riferimenti/S01.json"   # dettaglio dell'oggetto (oggetti/*.json di un lancio),
                                           # relativo al file del registro
    impronta: {risorse: [...], struttura: [...]}   # se manca, quella del dettaglio
```

Per ogni oggetto: somiglianza delle risorse e della struttura verso ogni serie (indice di
Jaccard, da 0 a 1) e classificazione rispetto alla più somigliante:

| classificazione | regola (soglie in `data/misure.yaml`, sezione `confronto_serie`) |
|---|---|
| `stessa_serie` | stesse risorse e struttura ≥ 0,90 |
| `variante` | altrimenti, risorse ≥ 0,50 oppure struttura ≥ 0,70 |
| `nuova` | nessuna serie oltre queste soglie |

Nel dettaglio (`confronto_serie`) ci sono anche la seconda serie candidata, se è quasi altrettanto
somigliante, le risorse in più e in meno, se la categoria è diversa da quella della serie e le
**novità**: errori WCAG (stesso `rule_id` e selettore) e misure oltre soglia o da verificare
(stessa misura e larghezza) che l'oggetto ha e l'oggetto di riferimento della serie no. Le
novità si calcolano per `stessa_serie` e `variante`, se il registro indica il dettaglio
dell'oggetto di riferimento. Senza `--serie`, `classificazione` vale `non_confrontato`.

Altre opzioni: `a11y-check --help`.

### Risultati

Con URL, file, cartelle, elenchi e sitemap, nella cartella `a11y-report/` (modificabile con `-o`):

- `report.html`: report leggibile, in italiano, con lo stato dei 55 criteri e il dettaglio per pagina;
- `report.json`: gli stessi dati per altri programmi (pipeline, fogli di calcolo, confronti nel tempo).

Con un file Excel la consolle scrive i dati per gli anelli successivi della catena
(`docs/catena.md`, §5) in una cartella nuova per ogni lancio, per default
`uscite/<AAAA-MM-GG_hhmm>_<nome del file Excel>/` (con `-o` un'altra, purché non contenga già
un lancio):

| file | contenuto |
|---|---|
| `lancio.json` | versione dello schema, della consolle e di axe-core, date e durata, file Excel e foglio, registro delle serie usato, larghezze, misure, opzioni, conteggi degli esiti |
| `riepilogo.csv` | una riga per ogni riga del file Excel, anche quelle con problemi di ingresso: esito, risposta, serie e classificazione, errori WCAG, misure oltre soglia, novità, stati, durata, file di dettaglio |
| `misure.csv` | una riga per oggetto × misura × larghezza × stato, con `input_id` in prima colonna |
| `oggetti/<foglio>_<riga>.json` | dettaglio di un oggetto: risposta, errori WCAG raggruppati (stati e larghezze in cui compaiono), misure, pagine, esplorazione |
| `report.html` | il report per il controllo a occhio (si toglie con `--no-html`) |

Le righe con lo stesso URL hanno un dettaglio solo, quello della prima riga (`uguale_a`). I CSV
sono in UTF-8 con la virgola come separatore. La struttura è indicata da `schema_version`, che
aumenta a ogni modifica.

Gli esiti usano il vocabolario W3C [EARL](https://www.w3.org/TR/EARL10-Schema/):
`failed` (errore) e `cantTell` (da verificare). Gli errori trovati dentro iframe di altre
origini (video incorporati, contenuti di terzi) sono segnati come `third_party` e contati a parte.

### Codice di uscita (per la CI)

| Codice | Significato |
|---|---|
| 0 | nessun errore bloccante |
| 1 | errori bloccanti trovati |
| 2 | nessuna pagina da controllare, file Excel senza le colonne richieste, oppure almeno una pagina non si è aperta |

Cosa è "bloccante" si sceglie con `--fail-on`:
`errori` (default: ogni errore sui contenuti propri), `errori-obbligatori` (solo i criteri
richiesti dalla EN 301 549 v3.2.1), `nessuno` (solo report).

## Test

```bash
pytest                 # unit test + test con browser su pagine di prova (circa due minuti)
pytest -m act          # regressione sui test case ACT del W3C (circa 6 minuti)
```

La regressione ACT scarica [`testcases.json`](https://www.w3.org/WAI/content-assets/wcag-act-rules/testcases.json)
dal W3C e, per ogni test case di una regola ACT che axe-core dichiara di implementare,
confronta l'esito con quello atteso. Fallisce se c'è un **falso positivo** (errore segnalato
su un esempio corretto). Le differenze note e motivate sono in `tests/act/known_differences.yaml`;
il riepilogo completo finisce in `reports/act-summary.json`.

Variabili d'ambiente utili:

| Variabile | Uso |
|---|---|
| `A11Y_BROWSER_CHANNEL=chrome` | usa Google Chrome installato invece del Chromium di Playwright |
| `A11Y_AXE_PATH` | percorso di un `axe.min.js` diverso da `node_modules/axe-core/axe.min.js` |
| `ACT_TESTCASES`, `ACT_BASE_URL` | copia locale dei test case ACT (per esempio da [w3c/wcag-act-rules](https://github.com/w3c/wcag-act-rules)) |
| `ACT_RULES` | limita la regressione ad alcune regole ACT (ID separati da virgola) |
| `WCAG_JSON` | copia locale di [wcag.json](https://www.w3.org/WAI/WCAG22/wcag.json) per il confronto del catalogo |

La CI (GitHub Actions, `.github/workflows/ci.yml`) esegue i test a ogni push e la
regressione ACT ogni lunedì o su richiesta.

## Struttura

```
src/a11y_pipeline/
  cli.py            riga di comando (a11y-check)
  excel.py          ingresso da file Excel: oggetti con URL, categoria e input_id
  sources.py        da URL, file, cartelle, elenchi e sitemap all'elenco di pagine
  browser.py        Playwright: apertura pagine, viewport, login, banner
  runner.py         pagine × stati × larghezze × motori e misure; caricamento degli scenari
  widths.py         larghezze della finestra provate in un lancio (--larghezze)
  measures.py       formato, soglie e catalogo delle misure di responsività, usabilità e tecnologia
  data/misure.yaml  definizioni e soglie delle misure
  pagejs.py         funzioni JavaScript comuni alle misure (visibilità, selettori, blocchi di testo)
  responsive.py     misure R1-R6, R8-R10 (e criterio 1.4.10 a 320 px) e T2
  pointer.py        misure R7a e R7b (passaggio del mouse e trascinamenti, ascoltatori via CDP)
  usability.py      misure U1-U10: eventi, rete, contenuto della pagina, Esc nelle finestre
  technology.py     misure T1, T3-T6 (segni di età: solo indizi)
  fingerprint.py    impronta del modello (risorse, librerie, generatore, struttura)
  series.py         confronto con il registro delle serie (--serie)
  output.py         uscita di un lancio da Excel: lancio.json, riepilogo.csv, misure.csv, oggetti/
  explore.py        esplorazione automatica di pagine e stati (--esplora)
  engines/axe.py    axe-core iniettato nella pagina e in ogni iframe (runPartial/finishRun)
  models.py         formato comune dei risultati (esiti EARL)
  catalog.py        55 criteri, fasce e clausole EN 301 549
  data/catalog.yaml catalogo
  report.py         riepilogo per criterio, report JSON e HTML
tests/              unit test, test con browser, regressione ACT
  fixtures/oggetti.xlsx   Excel di prova (si rigenera con fixtures/crea_oggetti_xlsx.py)
  fixtures/serie/         registro delle serie di prova, con un dettaglio di riferimento
  fixtures/pages/media/   immagini e suono delle pagine di prova (si rifanno con fixtures/crea_media.py)
examples/           esempio di scenario
docs/catena.md      la catena di analisi e restyling di cui la consolle è il primo anello
```

### Aggiungere un motore

Un motore è una classe con `name`, `version` e `scan(page, page_url, state) -> list[Finding]`
(vedi `engines/__init__.py`). Con `covered_criteria()` dichiara quali criteri controlla: senza,
il report non può dire "nessun errore rilevato" sui criteri che solo lui copre. Il candidato
naturale è [IBM Equal Access](https://github.com/IBMa/equal-access) (Apache-2.0), che come axe
si inietta nella pagina; poi va registrato in `get_engine()`.

### Aggiungere una misura

1. La definizione (nome, categoria, larghezze, unità, soglia, criterio WCAG collegato) va in
   `data/misure.yaml`.
2. Il modo di misurare è una classe registrata con `@register("ID")` (vedi `responsive.py`,
   `usability.py` e `technology.py`), con `run(page, page_url, width, state, specs)` che restituisce i risultati
   (`spec.result(...)`). Una classe può eseguire più misure che guardano gli stessi elementi.
   Se deve ascoltare gli eventi fin dal caricamento, ha anche `attach(page)`. Una misura che
   agisce sulla pagina (come U5) dichiara `changes_page = True` e, se va eseguita solo
   nell'esplorazione automatica, `exploration_only = True`.
3. Una pagina di prova in `tests/fixtures/pages/` con almeno un caso che la fa scattare e uno
   che non la fa scattare (`docs/catena.md`, §8).

### Aggiornare axe-core

1. `npm install --save-exact axe-core@<versione>`
2. `pytest` e `pytest -m act`
3. se compaiono falsi positivi, capire se sono regressioni del motore o differenze accettabili
   (in quel caso aggiungerle a `tests/act/known_differences.yaml` con la motivazione)

## Limiti noti

- Il controllo vede la pagina nello stato in cui si trova: i contenuti nascosti (accordion,
  finestre modali, schede) vanno aperti con uno scenario oppure con `--esplora`.
- L'esplorazione automatica clicca soltanto: non vede i contenuti che compaiono trascinando, al
  passaggio del mouse, con gesti o compilando moduli, né quelli disegnati in un `canvas` senza
  comandi corrispondenti. Prova i comandi del documento principale, non quelli dentro gli iframe.
  Le pagine che cambiano da sole (caroselli, animazioni) possono far sembrare "nuovo" ogni stato
  e consumare i limiti prima del tempo.
- I documenti non HTML (SVG, PDF) e le pagine che si ricaricano o cambiano indirizzo da sole
  non vengono controllati: compaiono tra le "pagine non controllate".
- axe-core segnala come errori alcuni casi che le regole ACT considerano corretti (vedi
  `tests/act/known_differences.yaml`): per esempio pulsanti con icone da font a legature.
- `target-size` (2.5.8) è l'unica regola axe per i criteri nuovi di WCAG 2.2: si può
  disattivare con `--disable-rule target-size`.
- Le misure di responsività, il controllo del Reflow e l'impronta guardano il documento
  principale, non il contenuto degli iframe. Il Reflow non verifica i contenuti che scorrono in
  orizzontale per natura (per esempio il testo verticale), per i quali il criterio usa
  un'altezza di 256 px.
- U1 e U2 si misurano solo alla larghezza di base: le risorse caricate solo dalle versioni
  strette della pagina non vengono controllate.
- R5 non calcola l'eccezione di spaziatura del criterio 2.5.8: è solo un'indicazione. U4
  riconosce i caratteri icona dal nome del font (icon, awesome, material, symbol...) e dai
  caratteri ad uso privato di Unicode.
- R9 e T2 trovano il blocco principale scendendo da body nel figlio più grande: con
  impaginazioni insolite (contenuto e barra laterale affiancati, blocchi posizionati) il blocco
  trovato può essere solo una parte del contenuto.
- U6 conta le richieste finite entro il momento della misura: audio e video in streaming
  restano "in corso" e non contano. U7 dipende dalla rete del PC che lancia.
- R7a e R7b non vedono gli ascoltatori che un framework attacca alla radice del documento e
  smista da sé (React, eventi delegati di jQuery): sono elencati nel dettaglio come
  "ascoltatori sulla radice". Le regole CSS dei fogli di altri domini non si possono leggere
  (contate in `fogli_non_leggibili`). R7b con `mousedown` più un `mousemove` sul documento può
  segnalare anche comandi che non si trascinano: per questo l'esito è `da_verificare`.
- U5 prova solo le finestre che l'esplorazione apre cliccando, con Esc premuto dove si trova il
  focus dopo il clic.
- T4 scarica le GIF per contarne i fotogrammi (con i cookie della sessione): quelle che non si
  possono scaricare contano come possibili GIF animate.

## Licenze e attribuzioni

- [axe-core](https://github.com/dequelabs/axe-core) è distribuito da Deque con licenza
  MPL-2.0; viene installato con npm e non è incluso in questa repository.
- I titoli dei criteri nel catalogo sono tratti da
  [WCAG 2.2](https://www.w3.org/TR/WCAG22/) (W3C Document License); fasce e mappatura
  EN 301 549 sono aggiunte di questo progetto.
