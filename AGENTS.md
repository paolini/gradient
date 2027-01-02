# Indicazioni per gli agenti

Gradient è un registro delle valutazioni universitarie, in produzione e in sviluppo continuo: tabelle delle prove con voti e colonne calcolate, preparazione e stampa dei compiti, lettura ottica, portale pubblico. Gli utenti sono pochissimi.

Questo file contiene soltanto regole e vincoli. Il resto sta altrove:

- [DOCUMENTATION.md](DOCUMENTATION.md): descrizione funzionale, decisioni concordate con il committente, questioni aperte. Leggere le sezioni pertinenti prima di proporre o fare modifiche.
- [DEVELOPMENT.md](DEVELOPMENT.md): architettura, migrazioni, route, operazioni GraphQL, test, immagine Docker.
- [README.md](README.md): breve descrizione e avvio locale e di produzione; mantenerlo sintetico.

Non aggiungere qui cronologia, elenchi di funzionalità o migrazioni, esiti di test, numeri di versione: la storia è in git.

## Metodo di lavoro

- Il prossimo lavoro funzionale si concorda con l'utente. Se una scelta aperta influenza il lavoro richiesto, esplicitarla e discuterla, senza trasformarla in un requisito. Proposte e suggerimenti non sono decisioni approvate.
- Documentazione in italiano. Distinguere decisioni, proposte e questioni aperte, e ciò che è implementato da ciò che è previsto. Aggiornarla quando si concorda una decisione o cambia il comportamento, mantenendo coerenti i quattro file.
- Esempi, valori predefiniti e documentazione si rivolgono a uno sviluppatore generico (per esempio MariaDB sulla porta 3306), non all'ambiente personale del committente.
- Non mostrare né versionare credenziali; non copiarle da MatBit. Non includere CSV reali senza autorizzazione: quello in `examples/` è approvato.
- Non modificare configurazioni esterne al repository, cancellare volumi o alterare utenti del database senza una richiesta specifica.
- Non dare per scontato che i servizi locali siano avviati. Riavviare il backend dopo modifiche a `.env` o alle dipendenze.

## Strumenti e verifiche

Backend Python con FastAPI, Strawberry, SQLAlchemy e Alembic su MariaDB; frontend React e TypeScript con Vite; Typst per testi e stampe. Dipendenze con uv e npm, lockfile versionati.

- `make check`: dipendenze Python e tipi del frontend.
- `make test`: test senza database.
- `make test-db`: test su MariaDB, dopo `make migrate`; usano un database di sviluppo e rimuovono soltanto i propri dati.
- `make build`: frontend di produzione.
- `make schema`: da eseguire dopo ogni modifica GraphQL; aggiorna `schema.graphql`, che i test confrontano.

Nuove librerie soltanto dopo conferma dell'utente. In particolare:

- evitare OpenCV salvo necessità;
- non aggiungere PyTorch o transformers al progetto principale: il riconoscimento della scrittura è il servizio separato e facoltativo `ocr/`;
- i pacchetti Typst sono soltanto quelli approvati e inclusi in `gradient/typst_packages/`, senza scaricamenti a runtime.

## Regole del codice

### Database e storico

- Una sessione per operazione; mai condividere un'`AsyncSession` tra resolver concorrenti.
- Corsi, tabelle, righe, colonne e celle si modificano ed eliminano tramite l'ORM, mai con UPDATE o DELETE in blocco né affidandosi alle cascate: lo storico (`gradient/history.py`) non li vedrebbe.
- Il backend non applica migrazioni nel lifespan; nel container soltanto con `GRADIENT_AUTO_MIGRATE=true`.
- Le revisioni degli esercizi sono immutabili e non si eliminano. I test che ne creano le rimuovono con `tests/revision_cleanup.py`.
- Errori del database: messaggio generico al client, diagnosi nei log senza credenziali né dettagli grezzi del driver. Gli errori operativi riconosciuti non producono traceback; quelli imprevisti sì, quindi non disabilitare globalmente il logging.

### Accesso

- `Store.require` è il controllo «docente del corso» e vale per tutto. `Store.table_access` serve soltanto alle operazioni aperte a chi riceve una condivisione: non allargare il primo per ottenere il secondo.
- Ogni lettura di revisioni passa da `visible_revisions`, l'accesso ai contenitori dei corsi da `teaching_courses`. Nulla di invisibile deve trapelare, nemmeno nei conteggi.
- GraphQL richiede l'autenticazione, salvo il campo `public` (`gradient/public_access.py`). Sono pubblici inoltre soltanto i documenti in `/compiti` e la pagina `/r/{codice}`, e mostrano soltanto ciò che un docente ha attivato. Non aggiungere dati degli studenti a queste uscite.
- Con il cookie di sessione ogni POST e le route di stampa richiedono `X-Gradient-Request: 1` e, se presente, un'`Origin` corrispondente ad `AUTH_BASE_URL`. Con `Authorization: Bearer` vale soltanto il token, senza ricadere sul cookie.
- I token in sola lettura non eseguono mutation. Token, docenti, inviti e condivisioni si gestiscono soltanto con la sessione del browser.
- Di sessioni, token e inviti si conserva soltanto l'hash; il codice del link delle risposte è invece in chiaro per scelta.
- L'identità OAuth viene da userinfo HTTPS, con state e PKCE: non decodificare ID token senza verificarli.
- Un'identità nuova si collega a un utente esistente soltanto tramite email verificata e se l'utente è unico. Non unire automaticamente utenti già esistenti, né assegnare corsi senza docenti.

### Interfaccia e stampa

- Date sempre giorno.mese.anno senza zeri iniziali (20.1.2027), mai gg/mm/aaaa: `format_date` nel backend, `formatDate` e `formatDateTime` nel frontend.
- I nomi dei file scaricati, anche dentro gli ZIP, iniziano con la data della prova in formato inverso, se indicata (`2027-01-20-…`).
- Nei modelli di stampa le scritte sono nere, mai grigie: le stampanti le retinano. Fa eccezione il foglio di un elaborato da consultare.
- `exam_solutions.typ` ed `exam_solutions_html.typ` mostrano lo stesso contenuto: modificarli insieme. L'`iframe` dei documenti HTML non deve ammettere script.
- La lettura ottica usa le coordinate delle caselle registrate alla stampa, senza ricalcolarle.

## Vincoli funzionali

Sono decisioni da non cambiare senza accordo; i dettagli sono in DOCUMENTATION.md.

### Corsi, prove e studenti

- Un corso è una specifica edizione dell'insegnamento. I docenti hanno tutti gli stessi permessi, senza proprietario; nessuno rimuove gli altri e soltanto l'ultimo può eliminare il corso.
- Ogni tabella è una prova. Ogni compito appartiene a una prova e ne usa la data; una prova con compiti non si elimina.
- Gli utenti che accedono sono distinti dagli studenti valutati, che possono non avere un account.
- Ogni riga ha un identificatore interno stabile. La matricola collega le righe tra tabelle, può mancare e non si ripete nella stessa tabella. Mai collegare righe per posizione o unirle per nome e cognome; una nuova matricola è un nuovo studente.
- Nome e cognome appartengono alla singola tabella e non si sincronizzano.
- DSA e DIS sono flag indipendenti, vuoto significa no, e non si propagano ad altri corsi o anni.
- L'importazione CSV è atomica e ricontrollata dal server. In una tabella esistente aggiunge righe e aggiorna soltanto i campi anagrafici associati; non elimina gli assenti e non tocca le celle personalizzate. Non filtra automaticamente «Cancellazioni».
- Il riepilogo del corso, non ancora implementato, non è una prova e non deve imporre una colonna per ogni esame.

### Voti e colonne

- La priorità è la rapidità di inserimento, come in un foglio di calcolo.
- Un voto è una base decimale esatta più un modificatore separato, da conservare sempre, anche la lode che nei calcoli vale zero. Modificatori ammessi: `+`, `-`, `L`, `R`, `C`, scelti per colonna; il campo resta una stringa estensibile, ma non abilitarne altri.
- `7,5+` si rifiuta nell'inserimento, ma la valutazione deve saper applicare un modificatore a una base decimale.
- `R`, `C` e gli stati della colonna (ritirato, assente…) nei calcoli valgono come vuoto. Altre informazioni, come presenza e consegna, stanno in colonne separate.
- Il vuoto è l'assenza della cella, diverso da zero; non salvare celle senza valore. Le colonne flag hanno tre stati: sì, no, vuoto.
- Voti e punteggi degli esercizi usano il tipo voto; le altre quantità il tipo numero. Altri tipi di colonna vanno approvati.
- Ordine, visibilità, ordinamento e filtro appartengono alla vista e non modificano la tabella. La vista predefinita non si salva; quelle con nome sono comuni ai docenti e cambiano soltanto con un salvataggio esplicito.

### Formule

- Una formula è un albero tipizzato scelto nell'interfaccia, non testo, con riferimenti per identificativo. Il server la calcola a ogni lettura con frazioni esatte, senza memorizzare il risultato.
- Un vuoto rende vuoto il risultato, salvo le eccezioni documentate. Si arrotonda soltanto se la formula lo chiede; i due decimali sono soltanto visualizzazione.
- Un voto copiato o scelto resta intero, con modificatore o stato; dove si calcola diventa un numero.
- Le formule possono usare altre prove dello stesso corso, senza cicli. Una colonna o una prova usata altrove non si elimina.
- Nessuna conferma o sovrascrittura manuale dei voti calcolati: le correzioni si esprimono con colonne e formule.

### Compiti ed elaborati

- La **variante del compito** è ciò che si stampa (codice e composizione); l'**elaborato** è il compito di uno studente e si riferisce a una variante. Più elaborati possono avere la stessa variante.
- Una variante con elaborati non si elimina e si ristampa soltanto con caselle identiche. Con varianti in uso gli esercizi non si aggiungono, tolgono o riordinano; si ammettono soltanto revisioni compatibili.
- Chiave e punteggi si ricavano sempre dalla revisione in uso, senza memorizzarli.
- Modificare un esercizio crea una revisione figlia e sposta soltanto il riferimento da cui si è partiti.
- Anomalie e conflitti (stesso codice, stesso studente) si segnalano per la revisione, senza sovrascritture automatiche.
- La lettura ottica ignora gli esercizi aperti.
- La registrazione nella tabella è esplicita e copia i valori, che poi non si aggiornano da soli. Le celle con un valore diverso si sovrascrivono soltanto dopo conferma.
- Nel portale tutto è spento finché un docente non lo attiva. Pubblicare testo, soluzioni o risposte chiede conferma se la prova non è certamente passata.

## Immagine e server

- Un solo worker Uvicorn: gli aggiornamenti in tempo reale usano un distributore in memoria. Mantenere `--timeout-graceful-shutdown`, altrimenti gli stream aperti bloccano l'arresto.
- L'immagine non contiene segreti e gira come utente non root. I log di accesso sono disabilitati perché le callback contengono codici OAuth.
- HTTPS è gestito da un proxy esterno; l'origine pubblica è `AUTH_BASE_URL`.

## Branch e rilasci

- Si lavora su `develop`, che non pubblica immagini. `main` riceve soltanto i rilasci: non fare push su `main` senza una richiesta esplicita.
- **Un push su `main` arriva in produzione in pochi minuti**: il workflow pubblica l'immagine su Docker Hub e il server si aggiorna da solo.
- La versione sta soltanto in `project.version` di `pyproject.toml`, nel formato X.Y.Z. Dopo averla cambiata eseguire `uv lock`, altrimenti la build dell'immagine fallisce. Ogni rilascio richiede una versione nuova: i tag pubblicati sono immutabili.
- Prima di un rilascio con una migrazione che elimina o converte dati, avvisare l'utente perché possa fare un backup del database.
- `origin` invia sia a GitHub sia a Codeberg; le Actions girano su GitHub. La procedura completa è in DEVELOPMENT.md, «Pubblicazione su Docker Hub».
- Il servizio `ocr/` ha versione e workflow propri.
- La licenza è AGPL-3.0-or-later: mantenere nel menu utente il link al codice sorgente.
