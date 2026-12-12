# Esperimento: riconoscimento della scrittura a mano (OCR)

Esperimento del 7 dicembre 2026, **non integrato nel codice in esecuzione**: Gradient non dipende da queste librerie e l'immagine Docker non include la cartella `experiments/`.

## Obiettivo

Valutare se un modello di riconoscimento della scrittura a mano completa possa leggere la matricola (ed eventualmente cognome e nome) scritta dagli studenti sui fogli dei codici anonimi, così da proporre l'abbinamento allo studente della tabella, da confermare in revisione. In seguito si potrebbe valutare anche per le risposte del quiz scritte a mano. Per poterlo provare è stato tolto l'obiettivo progettuale di contenere la RAM sul server.

## Metodo

`mnist_strips.py` compone matricole sintetiche di 6 cifre prese dalla parte di test di [MNIST](https://huggingface.co/datasets/ylecun/mnist) (cifre scritte a mano, invertite in nero su bianco, 34 px in celle da 40 px), in due configurazioni:

- cifre di seguito, senza caselle;
- ogni cifra in una casella stampata con bordo grigio scuro di 1 px.

Le immagini vanno al modello [TrOCR](https://huggingface.co/docs/transformers/model_doc/trocr) (`transformers`, PyTorch su CPU, 4 thread). Con `--digits` il decodificatore ammette soltanto token di cifre e usa la beam search con 4 ipotesi; nel confronto si considerano soltanto le cifre del testo letto. Una matricola è esatta se tutte le cifre coincidono; le cifre corrette si contano soltanto quando ne sono state lette 6. Il generatore casuale ha seme fisso, quindi le esecuzioni sono ripetibili.

## Risultati

Macchina di sviluppo, CPU, 4 thread:

| Modello | Opzioni | Caselle | Matricole esatte | Cifre corrette | Tempo per matricola | RAM massima |
|---|---|---|---|---|---|---|
| `microsoft/trocr-small-handwritten` | — | no | 40/100 | 309/600 | 0,27 s | 0,7 GB |
| `microsoft/trocr-small-handwritten` | — | sì | 4/100 | 51/600 | 0,28 s | 0,7 GB |
| `microsoft/trocr-small-handwritten` | `--digits` | no | 68/100 | 520/600 | 0,48 s | 0,7 GB |
| `microsoft/trocr-small-handwritten` | `--digits` | sì | 2/100 | 25/600 | 0,49 s | 0,7 GB |
| `microsoft/trocr-base-handwritten` | `--digits` | no | 51/60 | 351/360 | 4,41 s | 1,8 GB |
| `microsoft/trocr-base-handwritten` | `--digits` | sì | 47/60 | 335/360 | 3,40 s | 1,8 GB |

Osservazioni:

- soltanto il modello base è utilizzabile: circa 85% di matricole esatte e 97,5% di cifre corrette senza caselle;
- i bordi delle caselle peggiorano la lettura (vengono letti come «1»), molto con il modello piccolo. Se servono caselle, conviene stamparle in un colore chiaro da eliminare prima del riconoscimento;
- l'errore residuo (circa una cifra su 40) non basta per un abbinamento automatico, ma il confronto con le matricole della tabella dovrebbe correggere o segnalare gran parte degli errori su una cifra; i casi dubbi andrebbero in revisione manuale;
- circa 4 s per foglio sulla CPU: 100 fogli richiedono 6–7 minuti in background. La beam search si può ridurre per guadagnare velocità;
- ingombro: circa 1,2 GB di librerie (PyTorch CPU, transformers) più circa 1,3 GB di modello base, e quasi 2 GB di RAM durante il riconoscimento.

## Prova su scansioni reali (12 dicembre 2026)

Due scansioni di fogli reali del modello A4 con codici anonimi (Xerox, 40 e 37 fogli), compilati a mano dagli studenti con cognome, nome e matricola, confrontate con la tabella della prova (204 studenti). Né le scansioni né i dati degli studenti sono nel repository; il riferimento è stato ricavato leggendo i fogli a occhio, con i casi dubbi confermati dal docente.

`sheet_fields.py` registra la pagina con i segni agli angoli (come la lettura ottica), riconosce le pagine capovolte, ricampiona a 12 px/mm i tre campi del modello e toglie linea ed etichetta. `read_sheets.py` legge ogni campo con `trocr-base-handwritten` in due modi: lettura libera (beam search a 4; per la matricola soltanto cifre) e confronto con l'elenco chiuso dei valori della tabella, calcolando la log-verosimiglianza di ciascun valore data l'immagine. Per velocità si valutano soltanto i 20 valori più vicini alla lettura libera per distanza di edit, normalizzando le probabilità su di essi; un valore assente dalla tabella o fuori dalla shortlist costa una penalità fissa (8). Il punteggio di uno studente è la somma sui tre campi; il foglio si abbina se il migliore supera il secondo di almeno 5 e nessun altro foglio ha lo stesso migliore.

| Scansione | Fogli | Abbinati giusti | Abbinati sbagliati | In revisione |
|---|---|---|---|---|
| prima (parametri scelti su questa) | 40 | 40 | 0 | 0 |
| seconda (parametri fissati prima) | 37 | 36 | 0 | 1 (studente assente dalla tabella) |

Lungo il percorso del backend (ritagli a 300 dpi, servizio `ocr/`, `gradient/handwriting.py`) i risultati coincidono, in circa 16 s per foglio. Lì lo studente assente indicava come migliore lo studente di un altro foglio: la regola dei conflitti, che mandava in revisione entrambi, ora lascia abbinato il foglio che supera nettamente l'altro.

Letture libere esatte, sui fogli di studenti presenti nella tabella: matricola 60 su 76, nome 48, cognome 35. L'abbinamento funziona anche dove la lettura libera è lontana, perché il confronto con l'elenco chiuso e la combinazione dei tre campi assorbono gran parte degli errori. Casi presenti nella prova: due matricole scritte con una cifra diversa da quella della tabella, due studenti senza matricola nella tabella, un foglio scansionato capovolto, uno studente assente dalla tabella, un cognome con la vocale accentata scritta con l'apostrofo. Gli scarti più bassi tra gli abbinati (6–8) corrispondono a un campo che non corrisponde; la mediana è 16.

Errori di impostazione trovati durante la prova e corretti:

- normalizzare la probabilità includendo un candidato «altro» (la lettura libera) premiava gli studenti senza alcun campo corrispondente quando la lettura libera era sicura ma sbagliata: 9 fogli abbinati su 40;
- la tabella scrive le vocali accentate (Ò), gli studenti spesso l'apostrofo (O'): si valutano entrambe le forme;
- con le pagine a 200 dpi della lettura ottica un foglio scendeva sotto la soglia: i campi si ritagliano da una pagina a 300 dpi.

Tempi su CPU (4 thread): circa 28 s per foglio nella prima versione, dominati dal confronto con l'elenco, che ricalcolava per ogni valore le proiezioni dell'immagine nell'attenzione incrociata. Calcolandole una volta per campo (servizio `ocr/`) il confronto passa da circa 5 a 1,3 s per campo; resta la lettura libera con beam search, circa 3 s per campo.

## Limiti e prossimi passi

- Le cifre MNIST sono pulite e centrate: sulle scansioni reali la matricola libera è esatta in circa quattro fogli su cinque; l'abbinamento con la tabella compensa (vedi sopra).
- 77 fogli sono pochi: la soglia di 5 va verificata su altre scansioni, in particolare con più studenti assenti dalla tabella.
- La scrittura corsiva appoggiata sulla linea perde in parte il tratto inferiore quando la linea viene tolta.
- Non sono state provate le lettere delle risposte del quiz scritte a mano. Le risposte oggi si leggono dalle caselle annerite, verificate su fogli reali; il riconoscimento della scrittura sarebbe al più un aiuto per i fogli in revisione.
- Integrazione decisa il 12 dicembre 2026: servizio separato facoltativo in `ocr/`, con il modello scaricato nella build della sua immagine.

## Esecuzione

L'esperimento ha un progetto uv separato, con il proprio lockfile e PyTorch per CPU. Dalla cartella `experiments/ocr`:

```sh
uv sync
uv run python mnist_strips.py microsoft/trocr-small-handwritten 100 --digits
uv run python mnist_strips.py microsoft/trocr-base-handwritten 60 --digits --samples /tmp/ocr-samples
uv run python sheet_fields.py scansione.pdf ritagli/
uv run python read_sheets.py scansione.pdf studenti.json risultati/ --truth riferimento.json
```

`studenti.json` è la risposta GraphQL di `studentRows` (matricola, cognome, nome); `riferimento.json`, facoltativo, associa all'indice di ogni pagina l'indice dello studente giusto, o `null` per uno studente assente dalla tabella. Tenere scansioni, elenchi e risultati fuori dal repository.

Servono circa 1,2 GB per l'ambiente e una connessione a Internet al primo avvio: MNIST e i modelli si scaricano da Hugging Face nella cache locale. `--samples` salva la prima immagine di ogni configurazione; senza `--digits` il modello è libero di produrre qualunque testo.
