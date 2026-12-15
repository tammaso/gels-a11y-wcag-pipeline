# La catena di analisi e restyling degli oggetti multimediali

Documento di riferimento condiviso. Lo scrive e lo aggiorna Tommaso con Claude nel Project
"Analisi automatica oggetti multimediali" (Cowork). Chi modifica la consolle (Claude Code) lo
legge da qui e non lo cambia senza accordo: se qualcosa non torna, lo segnala a Tommaso.

Versione: 0.8 (3 dicembre 2026). Le soglie segnate "(proposta)" non sono ancora decise.

## 0. Cambio di destinazione della consolle

Finora la consolle è nata come strumento a sé: rilevare errori di accessibilità (WCAG 2.2 A/AA)
e produrre un report da leggere. Da ora diventa **il primo anello di una catena più grande**:
l'analisi e il restyling di centinaia di oggetti multimediali dei libri scolastici del Gruppo La
Scuola (gallerie, carte, schede, mini-siti, linee del tempo, glossari, video, audio), prodotti a
gruppi con gli stessi modelli. L'obiettivo finale è aggiornarli a layout moderni, responsivi e
accessibili, riapplicando le stesse correzioni a tutti gli oggetti dello stesso modello.

Conseguenze per lo sviluppo:

- **I dati prima del report.** Il prodotto principale è l'uscita strutturata (§5), letta da
  altri anelli (anche da Claude in un altro ambiente). La sua struttura va mantenuta stabile e
  ogni modifica va segnalata cambiando `schema_version`.
- **Non solo WCAG.** Oltre agli errori WCAG la consolle misura parametri di responsività e
  usabilità e rileva indizi tecnici di età (§6) e l'impronta del modello (§7). La parte WCAG resta rigorosa e
  separata nei dati.
- **Lavoro su scala.** Si lanciano elenchi di centinaia di URL: una pagina che non si apre o
  che va in errore non deve fermare il lancio, e il risultato di ogni pagina deve restare
  riconducibile alla riga di partenza (`id`, §3).
- **Uso autonomo ancora possibile.** Chi lancia la consolle su una singola pagina deve continuare
  a ottenere il report WCAG come oggi.
- Il README andrà aggiornato per descrivere il nuovo ruolo quando Tommaso lo decide.

## 1. La catena

| # | Anello | Chi | Entra | Esce |
|---|---|---|---|---|
| 1 | Consolle (questa repository) | script | file Excel con URL e categoria | JSON e CSV di misure automatiche, errori WCAG, impronta del modello |
| 2 | Analisi nel browser | Claude (Cowork) | uscita dell'anello 1 | controlli manuali e giudizi visivi (screenshot), solo sulla prima occorrenza di ogni modello e sugli oggetti anomali |
| 3 | Registri | Claude + Tommaso | anelli 1 e 2 | registro oggetti, registro modelli, registro problemi |
| 4 | Decisione e priorità | Tommaso | registri | per ogni modello: correggere il vecchio o migrare sul nuovo layout; ordine di lavoro |
| 5 | Correzioni | — | decisioni | modifiche registrate come "ricette" riapplicabili (di modello o di contenuto) |
| 6 | Verifica | anelli 1 e 2 | oggetti corretti | conferma delle correzioni, scoperta dei "falsi gemelli" |

Analisi e correzioni lavorano su copie diverse: l'analisi (anelli 1 e 2) si fa sugli oggetti
**online**, cioè su ciò che vedono gli studenti; le correzioni (anello 5) si fanno su **copie
offline** dei soli portali da modificare. La verifica (anello 6) si fa prima sulla copia offline
e poi online, dopo la pubblicazione. Decisioni prese:

- le copie si scaricano dall'FTP del server, non navigando il sito;
- Claude (anello 2) lavora sempre sugli indirizzi online;
- la copia scaricata ha la stessa struttura di percorsi dell'online: lo garantisce Tommaso.
- le correzioni si fanno sulle copie offline; le controlla Tommaso a mano e, se possibile, anche
  Claude (modo di apertura delle copie da definire); poi Tommaso le carica sull'FTP;
- requisito centrale: la lavorazione segue le opere nell'anno scolastico (settembre-luglio), quindi
  una correzione fatta su un oggetto a settembre deve poter essere riapplicata mesi dopo (per
  esempio a giugno) a un oggetto della stessa serie analizzato allora.
- il riferimento è l'anno scolastico: è Tommaso a dire, di volta in volta, se gli oggetti da
  analizzare appartengono all'anno in corso (si consulta lo storico delle correzioni di
  quell'anno) o sono nuovi. Ricette e registri sono organizzati per anno (es. `2026-27/`);
  dentro l'anno la serie di ogni oggetto si riconosce dall'impronta del modello (§7), con
  conferma di Tommaso. Le ricette di un anno passano all'anno successivo solo se Tommaso lo
  decide, con l'indicazione dell'anno di provenienza.

Da definire: versionamento e conservazione delle informazioni (§10).

La consolle è solo l'anello 1: il suo prodotto principale sono i dati per gli anelli successivi.
Il report HTML resta utile per il controllo a occhio, ma è secondario.

## 2. Cosa fa e cosa non fa la consolle

Fa: tutto ciò che si può **misurare** in modo ripetibile (WCAG automatici, misure di
responsività e usabilità, indizi tecnici di età, impronta del modello).

Non fa: giudizi visivi (sovrapposizioni viste negli screenshot, testi tagliati), voti da 1 a 5,
qualità dei testi alternativi, testo dentro le immagini, chiarezza dei comandi, coerenza nella
collana, giudizio estetico. Sono compiti dell'anello 2. In particolare il giudizio estetico
non va mai affidato alla consolle, nemmeno in forma di numeri che lo approssimano (numero di
colori, di dimensioni del testo, ombre...): lo danno Claude e Tommaso nell'anello 2.

Restano invariati: catalogo WCAG, fasce, esiti EARL (`failed`, `cantTell`), regressione ACT,
codice di uscita. Le nuove misure **non** influiscono sul codice di uscita.

## 3. Ingresso: file Excel (deciso il 3/12)

L'ingresso principale della catena è un file Excel (`.xlsx`) con due colonne: l'**URL**
dell'oggetto e la sua **categoria**. Gli ingressi attuali (URL singolo, file o cartella HTML,
`.txt`/`.csv`, sitemap) restano validi.

```bash
a11y-check oggetti.xlsx
a11y-check oggetti.xlsx --foglio "SS1 Arte" --colonna-url "Link" --colonna-categoria "Tipo"
```

Regole di lettura:

- **Foglio**: `--foglio NOME`; se manca, il primo foglio. I fogli di servizio creati dagli anelli
  successivi (per esempio `template_verificati`) non vanno mai letti come dati.
- **Colonne**: si riconoscono dal nome dell'intestazione, senza distinguere maiuscole,
  minuscole, spazi e trattini bassi. URL: `url`, `link`, `collegamento`, `indirizzo`.
  Categoria: `categoria`, `tipo_oggetto`, `tipo oggetto`, `tipo`. Con `--colonna-url` e
  `--colonna-categoria` si indicano nomi diversi. L'intestazione può non essere nella prima riga:
  vale la prima riga, tra le prime 10, che contiene entrambe le colonne. Se una delle due manca,
  la consolle si ferma (codice di uscita 2) e dice quale colonna non ha trovato.
- **Identificativo**: non serve una colonna apposita. Ogni oggetto è identificato da foglio e
  numero di riga di Excel (`input_id` = `"<foglio>!<riga>"`, per esempio `"SS1 Arte!93"`), che
  va riportato in tutte le uscite. È lo stesso numero di riga che usano gli anelli successivi.
- **Link nelle celle**: se la cella ha un collegamento ipertestuale, l'URL è la destinazione del
  collegamento, non il testo mostrato (che può essere "Apri" o un titolo). Altrimenti è il valore
  della cella, senza spazi iniziali e finali.
- **Valori, non formule**: leggere i valori calcolati (in openpyxl `data_only=True`).
- **Righe vuote**: ignorate. Una riga con categoria ma senza URL non si salta in silenzio: in
  uscita compare con esito `url_assente`. Un URL non `http(s)` compare con esito `url_non_valido`.
- **Righe nascoste o filtrate**: si analizzano comunque; in uscita `nascosta: true`.
- **URL ripetuti**: lo stesso URL (identico, parametri compresi) in più righe si analizza una
  volta sola e il risultato vale per tutte le righe (in uscita l'elenco degli `input_id`).
- **File che non sono pagine HTML** (video, audio, PDF, immagini: si riconoscono dal
  `Content-Type` della risposta): niente controlli HTML; in uscita tipo di contenuto, stato HTTP
  e dimensione. Li analizzano gli anelli successivi.
- **Categoria**: per ora non cambia i controlli; si riporta in uscita (`categoria`).
- Il file Excel non va mai modificato dalla consolle.
- Dipendenza nuova: `openpyxl`.

Test: un `.xlsx` di prova in `tests/fixtures/` con intestazione nella seconda riga, celle con
collegamento ipertestuale e testo diverso, righe vuote, una riga senza URL, un URL ripetuto, un
URL di un file non HTML, un foglio di servizio da ignorare.

## 4. Larghezze

Un solo lancio deve provare più larghezze (non un lancio per larghezza).

| nome | dimensione | perché |
|---|---|---|
| `320` | 320×640 | WCAG 1.4.10 Reflow |
| `375` | 375×812 | telefono |
| `768` | 768×1024 | tablet verticale |
| `1024` | 1024×768 | tablet orizzontale, PC piccoli |
| `1280` | 1280×800 | PC |
| `1920` | 1920×1080 | LIM, proiettori, schermi grandi |
| `812h` | 812×375 | telefono in orizzontale (schermo basso) |

- Le misure si fanno a tutte le larghezze in cui hanno senso (vedi colonna "larghezze" nel §6).
- axe per default solo a `1280` e `320` (configurabile), per non moltiplicare i tempi.
- Dopo ogni cambio di larghezza: ricaricare la pagina (gli script leggono la larghezza all'avvio),
  attendere la stabilizzazione, tornare in cima.
- Per le misure sulle immagini attendere `img.complete === true` (con un margine), per evitare
  falsi allarmi su immagini non ancora caricate.

## 5. Uscita (confermata il 3/12)

L'uscita ha un solo lettore: Claude, nell'anello 2. È pensata perché Claude legga il meno
possibile: prima un riepilogo di una riga per oggetto, poi il dettaglio solo degli oggetti che
lo richiedono, soprattutto le **novità rispetto alla serie** (§7). Claude non esegue comandi sul
PC: copia i file nel suo ambiente e li elabora lì, e ogni copia è al massimo di 50 file. Per
questo contano i file unici per tutto il lancio (riepilogo, misure) e i dettagli divisi per
oggetto.

Ogni lancio scrive una cartella (con `-o`; per default `uscite/<AAAA-MM-GG_hhmm>_<nome del file Excel>/`):

| file | contenuto |
|---|---|
| `lancio.json` | `schema_version`, versione della consolle e di axe-core, data, file Excel e foglio, registro delle serie usato, larghezze, opzioni, numero di oggetti, durata |
| `riepilogo.csv` | una riga per ogni riga del file Excel (anche quelle con problemi di ingresso) |
| `misure.csv` | una riga per oggetto × misura × larghezza × stato, con `input_id` in prima colonna |
| `oggetti/<foglio>_<riga>.json` | dettaglio di un oggetto (nome del file ripulito dai caratteri non ammessi) |
| `report.html` | report per il controllo a occhio, come oggi (si può escludere con `--no-html`) |

CSV in UTF-8, separatore `,`, campi tra virgolette quando serve.

### `riepilogo.csv`

| colonna | contenuto |
|---|---|
| `input_id`, `foglio`, `riga` | identificativo (§3) |
| `url`, `final_url`, `categoria`, `nascosta` | dal file Excel e dopo eventuali reindirizzamenti |
| `esito_ingresso` | `ok`, `url_assente`, `url_non_valido`, `non_raggiungibile`, `non_html`, `errore` |
| `http_status`, `content_type`, `dimensione_byte` | della risposta principale |
| `serie`, `classificazione` | serie candidata e `stessa_serie`, `variante`, `nuova` o `non_confrontato` (§7) |
| `somiglianza_risorse`, `somiglianza_struttura` | da 0 a 1, verso la serie candidata |
| `wcag_errori`, `wcag_da_verificare` | numero di errori (`failed`) e casi da verificare (`cantTell`), contenuti propri |
| `misure_oltre_soglia`, `misure_da_verificare` | id con larghezza, separati da spazio (es. `R1@320 R5@375`) |
| `novita` | numero di novità rispetto all'oggetto di riferimento della serie (§7) |
| `stati`, `durata_s` | stati controllati e tempo impiegato |
| `uguale_a` | per gli URL ripetuti: l'`input_id` della riga analizzata davvero |
| `file_dettaglio`, `errore` | percorso del dettaglio; messaggio d'errore se c'è stato |

### `oggetti/<foglio>_<riga>.json`

```json
{
  "input_id": "SS1 Arte!93",
  "foglio": "SS1 Arte",
  "riga": 93,
  "categoria": "Linee del tempo",
  "url": "https://...",
  "final_url": "https://...",
  "http_status": 200,
  "impronta": { "...": "vedi §7" },
  "confronto_serie": { "...": "vedi §7" },
  "misure": [ { "...": "vedi sotto" } ],
  "wcag": [ { "...": "errori come oggi, raggruppati" } ],
  "esplorazione": { "...": "riassunto: comandi provati, stati, pagine non controllate" }
}
```

- Errori WCAG **raggruppati**: stesso `rule_id` e stesso selettore in stati diversi diventano un
  solo errore con l'elenco degli stati. Frammento HTML tagliato a 300 caratteri.
- Gli errori dentro iframe di altre origini restano segnati `third_party` e contati a parte.

Ogni misura (in `misure` e, appiattita, in `misure.csv`):

```json
{
  "id": "R1",
  "nome": "scorrimento_orizzontale_pagina",
  "categoria": "responsivita",
  "fonte": "misura",
  "larghezza": "320",
  "stato": "iniziale",
  "valore": 148,
  "unita": "px",
  "soglia": "<= 2",
  "esito": "oltre_soglia",
  "wcag": "1.4.10",
  "elementi": ["#contenitore > table", "img.mappa"],
  "dettaglio": {}
}
```

- `categoria`: `responsivita` | `usabilita` | `tecnologia` | `modello`.
- `fonte`: `wcag` per gli errori del catalogo WCAG, `misura` per tutto il resto. Un errore WCAG
  è un requisito, una misura oltre soglia è un'indicazione per il restyling.
- `esito`: `ok` | `oltre_soglia` | `da_verificare` (serve un occhio umano) | `indizio` (solo
  tecnologia: segnale tecnico, non giudizio) | `non_misurabile` (con il motivo in `dettaglio.motivo`).
- `elementi`: al massimo 10 selettori, i più rilevanti.
- `wcag`: criterio collegato, se c'è, altrimenti `null`. Una misura collegata a un criterio WCAG
  non sostituisce l'esito WCAG: lo affianca.

Le soglie stanno in `data/misure.yaml` (id, nome, categoria, descrizione, metodo, larghezze,
unità, soglia, wcag), così si cambiano senza toccare il codice. Ogni cambio della struttura di
queste uscite si segnala aumentando `schema_version`.

## 6. Le misure

### Responsività

| id | nome | larghezze | metodo | soglia |
|---|---|---|---|---|
| R1 | scorrimento_orizzontale_pagina | tutte | `max(documentElement.scrollWidth, body.scrollWidth) − documentElement.clientWidth` | ≤ 2 px; a `320` anche errore WCAG 1.4.10, salvo contenuti che richiedono due dimensioni (vedi R2) |
| R2 | scorrimenti_interni | tutte | elementi con `overflow-x` auto/scroll e `scrollWidth > clientWidth + 2`; classificazione: `tabella` (contiene `table`), `componente_orizzontale` (classe, id o `aria-roledescription` con timeline, carousel, slider, swiper, slick, map, mappa), altrimenti `non_classificato` | classificati → `ok`; non classificati → `da_verificare` |
| R3 | elementi_fuori_schermo | tutte | elementi visibili (dimensioni > 0, non `display:none`, `visibility:hidden`, `opacity:0`) con `right > vw + 2` o `left < −2`, esclusi quelli dentro un antenato con overflow nascosto o scorrevole; valore = numero | 0 → `ok`; altrimenti `da_verificare` |
| R4a | corpo_testo | 320, 375, 1920 | dimensione calcolata del testo, pesata sul numero di caratteri, sugli elementi con testo proprio ≥ 20 caratteri; valore = mediana; in `dettaglio` minimo e quota di caratteri sotto 14 px | ≥ 16 px (proposta) |
| R4b | lunghezza_righe | 1280, 1920 | blocchi con ≥ 200 caratteri: caratteri per riga ≈ larghezza del contenuto / (dimensione del testo × 0,5); valore = mediana | 45–90 caratteri (proposta) |
| R5 | dimensione_comandi | 320, 375, 768 | elementi interattivi visibili (a, button, input, select, `[role=button]`, `[onclick]`, `cursor:pointer`), esclusi i link dentro il testo; valore = numero sotto 24×24; in `dettaglio` numero sotto 44×44 | 0 sotto 24×24 (WCAG 2.5.8, senza calcolo dell'eccezione di spaziatura: solo indicazione); 44×44 consigliato per il touch |
| R6a | immagini_ingrandite | 375, 1280, 1920 | immagini visibili larghe ≥ 150 px: `max(resa/naturale)` sui due lati; in `dettaglio` lato maggiore naturale | rapporto ≤ 1,3 e lato maggiore ≥ 450 px; nitidezza su schermi ad alta densità: rapporto ≤ 0,67 (proposta, solo indicazione) |
| R6b | immagini_deformate | tutte | differenza tra proporzioni rese e naturali, con `object-fit` fill | ≤ 5 % |
| R6c | media_non_adattivi | 320, 375 | video, iframe, object, embed, canvas visibili più larghi della finestra | 0 |
| R7a | contenuti_al_passaggio_mouse | 1280 | regole CSS (fogli leggibili) con `:hover` seguito da un discendente o fratello che cambiano display, visibility, opacity, max-height o transform; elementi con ascoltatori `mouseover`/`mouseenter` (CDP `DOMDebugger.getEventListeners`) non attivabili anche con il focus | → `da_verificare` (WCAG 1.4.13, e problema per touch e LIM) |
| R7b | trascinamenti | 1280 | `draggable=true` o ascoltatori `dragstart`, `pointerdown`/`mousedown` + `mousemove`, `touchstart` su elementi non di modulo | → `da_verificare` (WCAG 2.5.7) |
| R8 | copertura_elementi_fissi | 812h, 375 | area degli elementi `position: fixed/sticky` visibili, intersecata con la finestra, / area della finestra | ≤ 30 % (proposta) |
| R9 | larghezza_contenuto_schermi_grandi | 1920 | larghezza del blocco di contenuto principale (il blocco più grande dentro body) / larghezza della finestra; con R4a a 1920 | indicazione, nessuna soglia per ora |
| R10 | meta_viewport | una volta | contenuto del tag; esiti: assente, larghezza fissa, zoom bloccato (`user-scalable=no` o `maximum-scale` < 2, collegato a WCAG 1.4.4) | presente con `width=device-width` e zoom libero |

### Usabilità

| id | nome | metodo | soglia |
|---|---|---|---|
| U1 | risorse_mancanti | risposte 4xx/5xx di immagini, script, fogli di stile, audio, video (eventi di risposta di Playwright); elenco degli URL | 0 |
| U2 | errori_script | eccezioni JavaScript non gestite (`pageerror`) e messaggi di errore della console | 0 (indicazione) |
| U3 | avvio_automatico | audio o video in riproduzione, con audio attivo, 3 s dopo il caricamento, senza azioni dell'utente | 0 (collegato a WCAG 1.4.2) |
| U4 | comandi_solo_icona | elementi interattivi senza testo visibile (solo immagine, svg o carattere icona), anche se hanno un nome accessibile | indicazione |
| U5 | chiusura_con_esc | negli stati aperti dall'esplorazione che mostrano una finestra (`role=dialog`, `aria-modal`, o nuovo elemento fisso che copre > 30 % della finestra): premere Esc e controllare se si chiude | si chiude → `ok`; altrimenti `oltre_soglia` |
| U6 | peso_pagina | somma delle dimensioni delle risposte (eventi di Playwright, non Resource Timing: le risorse di altri domini lì valgono 0) fino a 10 s dopo il caricamento; in `dettaglio` numero di richieste e ripartizione per tipo | da decidere |
| U7 | tempo_caricamento | evento `load` e Largest Contentful Paint (PerformanceObserver), in ms; misurati sulla rete del PC che lancia, quindi confrontabili solo tra lanci nelle stesse condizioni | LCP ≤ 2500 ms (proposta) |
| U8 | plugin | `object`, `embed`, `applet`, file `.swf` | 0 |
| U9 | finestre_esterne | collegamenti con `target=_blank` e chiamate a `window.open` (contate con uno script iniettato all'avvio) | indicazione |
| U10 | giustificato_senza_sillabazione | blocchi con ≥ 200 caratteri, `text-align: justify` e `hyphens` diverso da auto | 0 (indicazione: leggibilità) |

### Tecnologia e segni di età (solo indizi: esito `indizio`, nessun giudizio estetico)

Dicono come è costruito l'oggetto, non se è bello: servono a stimare il lavoro di restyling.

| id | nome | metodo |
|---|---|---|
| T1 | caratteri_usati | prima famiglia effettiva (`font-family` calcolata) degli elementi con testo, pesata sui caratteri; in `dettaglio` l'elenco, se sono caratteri web caricati (`document.fonts`) e se sono caratteri di sistema (Times New Roman, Arial, Verdana, Tahoma, Comic Sans MS, Trebuchet MS, Georgia) |
| T2 | contenitore_larghezza_fissa | a 1280 e 1920: il blocco principale ha la stessa larghezza in px alle due larghezze, tra 760 e 1030 px |
| T3 | tabelle_di_impaginazione | tabelle senza `th` né `caption` che contengono blocchi o altre tabelle, o con `role=presentation` |
| T4 | gif_animate | immagini `.gif` (se possibile, controllo che abbiano più di un fotogramma) |
| T5 | elementi_html_superati | tag `font`, `center`, `marquee`, `blink`, `frameset`, `frame`, `big`, `tt`, `applet`; attributi `bgcolor`, `align` su body e tabelle |
| T6 | pulsanti_immagine | `input type=image`, oppure link o pulsanti il cui unico contenuto è un'immagine con testo alternativo non vuoto (probabile testo dentro l'immagine) |

## 7. Impronta del modello e confronto con le serie

### Impronta

Ogni oggetto HTML riceve un'impronta del modello con cui è costruito.

```json
"impronta": {
  "risorse": ["/edizioni-digitali/common/css/timeline.css", "/edizioni-digitali/common/js/timeline.js"],
  "librerie": {"jquery": "1.8.3"},
  "generatore": "Articulate Rise",
  "struttura": ["body>div.wrapper", "div.wrapper>div.timeline", "..."],
  "hash_risorse": "…",
  "hash_struttura": "…"
}
```

- `risorse`: fogli di stile e script dello stesso sito, ordinati, solo il percorso, senza
  parametri e senza parti che cambiano da una versione all'altra (numeri di versione, hash nei
  nomi dei file).
- `librerie`: nomi e versioni rilevabili dalla pagina (per esempio `jQuery.fn.jquery`).
- `generatore`: tag `meta name="generator"` o segni riconoscibili degli strumenti di authoring
  (Articulate Rise o Storyline, iSpring, Adobe Animate, H5P...).
- `struttura`: coppie genitore>figlio (tag più classi ordinate, senza id e senza classi con
  cifre) fino a 6 livelli sotto body, senza ripetizioni. Si riporta l'elenco, non solo l'hash,
  perché serve una somiglianza (oggetti dello stesso modello con piccole differenze).
- Gli hash servono per il confronto rapido "identico / non identico".

### Registro delle serie (ingresso facoltativo)

Con `--serie PERCORSO` la consolle legge il registro delle serie dell'anno scolastico. Il
registro lo scrivono gli anelli 2 e 3 (Claude e Tommaso) quando lavorano la prima occorrenza di
una serie; la consolle lo legge soltanto. Senza `--serie`, `classificazione` vale
`non_confrontato`.

```yaml
anno: "2026-27"
serie:
  - id: S01
    nome: "Linee del tempo - Avventure nell'arte"
    categoria: "Linee del tempo"
    oggetto_riferimento:
      input_id: "SS1 Arte!93"
      url: "https://..."
      dettaglio: "riferimenti/S01.json"   # file di dettaglio (§5) dell'oggetto di riferimento,
                                           # percorso relativo al file del registro
    impronta: { "...": "come sopra" }
```

### Confronto

Per ogni oggetto HTML, verso ogni serie del registro:

- `somiglianza_risorse` = indice di Jaccard tra gli insiemi di `risorse`;
- `somiglianza_struttura` = indice di Jaccard tra gli insiemi di `struttura`.

Classificazione rispetto alla serie più somigliante (soglie in `data/misure.yaml`, **da tarare
sui primi lanci reali**):

| classificazione | regola (proposta) |
|---|---|
| `stessa_serie` | `hash_risorse` uguale e `somiglianza_struttura` ≥ 0,90 |
| `variante` | non `stessa_serie`, ma `somiglianza_risorse` ≥ 0,50 oppure `somiglianza_struttura` ≥ 0,70 |
| `nuova` | nessuna serie oltre queste soglie |

Nel dettaglio dell'oggetto:

```json
"confronto_serie": {
  "serie": "S01",
  "classificazione": "stessa_serie",
  "somiglianza_risorse": 1.0,
  "somiglianza_struttura": 0.94,
  "seconda_candidata": {"serie": "S07", "somiglianza_risorse": 0.4, "somiglianza_struttura": 0.61},
  "risorse_in_piu": [],
  "risorse_in_meno": [],
  "categoria_diversa": false,
  "novita": [
    {"fonte": "wcag", "rule_id": "image-alt", "selettore": "#nodo12 img", "wcag": "1.1.1"},
    {"fonte": "misura", "id": "R1", "larghezza": "320", "esito": "oltre_soglia"}
  ]
}
```

- `novita`: errori WCAG (stesso `rule_id` e stesso selettore) e misure con esito `oltre_soglia`
  o `da_verificare` (stesso `id` e stessa larghezza) presenti in questo oggetto ma non
  nell'oggetto di riferimento della serie. Sono il segnale principale per Claude: un oggetto
  `stessa_serie` senza novità segue il percorso breve; con novità, si torna all'analisi completa
  delle parti nuove.
- `seconda_candidata`: solo se le somiglianze sono vicine a quelle della prima (differenza
  minore di 0,10), per segnalare ambiguità.

## 8. Test

Ogni misura ha una pagina di prova in `tests/fixtures/pages/` con almeno un caso che la fa
scattare e uno che non la fa scattare, come per i test attuali.

## 9. Ordine di lavoro

1. Ingresso da Excel (§3).
2. Uscita (§5): `lancio.json`, `riepilogo.csv`, `misure.csv`, `oggetti/*.json`; più larghezze in
   un lancio (§4).
3. R1, R2, R3, R10, U1, U2 e impronta del modello (§7).
4. Confronto con il registro delle serie (§7). Per provarlo basta un registro di prova scritto a
   mano a partire da un primo lancio.
5. R4–R6, R8, R9, U3, U4, U6–U10, T1–T6.
6. R7, U5 (richiedono gli ascoltatori di eventi o l'esplorazione).

## 10. Decisioni ancora aperte (da prendere nel Project Cowork)

Nessuna di queste blocca i punti 1-6 del §9: le soglie si scrivono in `data/misure.yaml` con i
valori proposti e si cambiano dopo.

- Soglie di classificazione delle serie (§7), da tarare sui primi lanci reali.
- Dove sta il registro delle serie e il resto del materiale di lavoro (repository separata,
  organizzata per anno scolastico).
- Soglie segnate "(proposta)" e soglie "da decidere" (peso della pagina).
- Contesti d'uso prevalenti (LIM, PC, telefoni degli studenti): possono cambiare larghezze e
  priorità.
- Versionamento e conservazione delle informazioni: in git vanno log e registri, non le copie
  intere (decisione di Tommaso); struttura da definire.
- Come Claude apre le copie offline per i controlli visivi (server locale sul PC di Tommaso?).
- I voti da 1 a 5 per responsività, usabilità ed estetica non si calcolano nella consolle: li
  assegna l'anello 2, usando queste misure.
