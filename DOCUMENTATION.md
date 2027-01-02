# Documentazione funzionale

Questo file raccoglie la descrizione funzionale del registro delle valutazioni e le decisioni concordate con il committente. I dettagli tecnici sono in [DEVELOPMENT.md](DEVELOPMENT.md); le istruzioni per gli agenti in [AGENTS.md](AGENTS.md).

Il progetto è nella fase di definizione dei requisiti e sviluppo del primo prototipo. Le funzionalità descritte come previste o da definire non vanno considerate già progettate o implementate.

## Obiettivo

Applicazione web per inserire e gestire i risultati di compitini, esami scritti e orali dei corsi universitari. L'obiettivo principale è rendere l'inserimento dei voti rapido e naturale come in un foglio di calcolo, mantenendo dati strutturati e calcoli configurabili. È previsto un utilizzo ridotto, con pochissimi utenti.

Le date mostrate e stampate dall'applicazione usano il formato giorno.mese.anno senza zeri iniziali, per esempio 20.1.2027, e non gg/mm/aaaa, che è ambiguo (deciso il 12 dicembre 2026).

## Stato del prototipo

Sono implementati:

- login Google e UniPi, sessioni revocabili, più docenti per corso con inviti tramite link e isolamento dei corsi per docente;
- creazione e lettura di corsi, tabelle e righe studente tramite GraphQL e interfaccia React;
- importazione iniziale CSV con anteprima, associazione delle colonne e salvataggio atomico, con email e flag DSA/DIS;
- caricamento di un CSV in una tabella esistente, con aggiunta delle matricole nuove e aggiornamento dell'anagrafica di quelle presenti;
- esportazione in CSV di una vista della tabella (righe del filtro nell'ordine della vista, colonne visibili);
- esportazione in PDF di una vista della tabella e copia negli appunti, da incollare in email, documenti e chat;
- grafico della distribuzione di una colonna sulle righe mostrate dalla vista;
- colonne personalizzate di tipo flag, voto e testo, con modifica delle celle nella griglia da tastiera, comprese le colonne anagrafiche;
- viste con nome della tabella, comuni ai docenti: ordine e visibilità delle colonne, ordinamento e filtro delle righe;
- archivio personale degli esercizi a risposta multipla e a risposta aperta, con varianti, testi Typst, risposta corretta o soluzione, punteggio degli esercizi aperti, ricerca e anteprima;
- esercizi del corso: proposte di esercizi da cui scegliere per i compiti del corso, accessibili a chi insegna nel corso, con le stesse funzioni dell'archivio personale;
- preparazione dei compiti a risposta multipla nel corso, con esercizi copiati dall'archivio, schema di punteggio e generazione delle varianti del compito, personali o anonime, ciascuna con un codice e la chiave di correzione, e stampa in PDF con un foglio per variante;
- elaborati: i compiti degli studenti, con variante, studente, risposte e punti degli esercizi aperti, creati rendendo definitive le varianti stampate, dalla tabella o a mano e riempiti dalla lettura ottica o dall'inserimento a mano;
- link pubblico, attivabile dal docente, con le risposte giuste di ogni codice;
- portale pubblico, senza login, con corsi, docenti, prove, testi e soluzioni che i docenti scelgono di pubblicare;
- PDF delle soluzioni del compito e del testo degli esercizi, con tutte le varianti, da distribuire agli studenti;
- compiti con due o tre esercizi a risposta aperta, stampati su un A3 fronte-retro piegato a libretto oppure, se sono due, su un A4 fronte-retro, con quattro esercizi in due parti consegnate separatamente, su due A4 o due A3, o con un elenco di domande aperte su un A4 senza spazio per le risposte, con codici facoltativi (variante unica senza codice);
- token API personali per l'accesso programmatico a GraphQL, con permessi completi o in sola lettura;
- registrazione dei risultati degli elaborati nella tabella del compito (codice, risposte, risposte attese, punteggio, esatte, sbagliate, vuote), con anteprima e conferma dei valori diversi;
- abbinamento dei fogli delle varianti anonime agli studenti della tabella del compito tramite il riconoscimento di cognome, nome e matricola scritti a mano, con un servizio facoltativo separato;
- storico delle modifiche e delle eliminazioni nelle tabelle dei corsi, memorizzato nel database e non ancora consultabile dall'interfaccia;
- condivisione di una tabella, limitata alle colonne scelte, con utenti che non sono docenti del corso (per esempio i tutor);
- aggiornamenti in tempo reale della griglia delle tabelle e delle pagine del compito e della scansione (vedi «Aggiornamenti in tempo reale»).

Non sono ancora implementati collegamento account, pannello amministrativo, importazione ed esportazione dei compiti, riepilogo del corso.

## Accesso

Chiunque completi il login con **Google** o **UniPi (WSO2)** può accedere e creare corsi; ciascun utente può leggere e modificare soltanto i corsi di cui è docente, comprese tabelle e righe studente. I controlli sono applicati dal backend anche quando vengono inviati direttamente gli ID. L'accesso degli studenti ai propri risultati è previsto ma non implementato (vedi «Prove e portale pubblico»).

### Docenti del corso

Decisioni concordate il 10 dicembre 2026, implementate lo stesso giorno (migrazione `0016`):

- un corso può avere più **docenti**, con un unico ruolo: non c'è distinzione fra proprietario e docente. Tutti i docenti hanno gli stessi permessi su tutto il corso: dettagli, tabelle, voti, compiti, stampe, scansioni ed esercizi del corso. Chi crea il corso ne è il primo docente;
- un docente ne aggiunge altri con un **link di invito**, dalla sezione «Docenti» della pagina del corso. Il link vale una sola volta e scade dopo 7 giorni; è mostrato una sola volta e Gradient ne conserva soltanto un'impronta. Gli inviti in attesa sono elencati con autore e scadenza e ogni docente può revocarli. Chi apre il link, dopo il login con l'account che vuole usare (Google o UniPi), vede il nome del corso e diventa docente confermando con «Accetta l'invito». L'invito non dipende dall'email, quindi funziona anche per chi non ha mai fatto accesso e non rivela chi è registrato;
- nessun docente può rimuovere gli altri: ognuno può soltanto **abbandonare** il corso. L'ultimo docente non può abbandonarlo, così un corso ha sempre almeno un docente;
- soltanto l'ultimo docente rimasto può **eliminare** il corso, dopo aver scritto il nome del corso per conferma. L'eliminazione rimuove tabelle, righe, colonne, celle e viste (registrate nello storico), compiti con codici, stampe e scansioni, esercizi del corso e inviti; le revisioni degli esercizi restano, come sempre;
- docenti e inviti si gestiscono soltanto dall'interfaccia web, non con un token API, perché cambiano chi accede al corso;
- le viste salvate delle tabelle sono comuni a tutti i docenti, lo storico registra l'utente di ogni modifica e l'elenco delle versioni degli esercizi ne mostra l'autore.

Restano aperti eventuali ruoli ulteriori, oltre alla condivisione delle tabelle (sezione seguente).

### Condivisione delle tabelle

Deciso e implementato il 15 dicembre 2026 (migrazione `0028`). Una tabella si può **condividere** con utenti che non sono docenti del corso, dando loro accesso a quella sola tabella e soltanto ad alcune colonne. Il caso d'uso principale sono i tutor che correggono i compiti; la condivisione sostituisce il passaggio del CSV descritto in «Correzione affidata ai tutor». Non esiste un ruolo «tutor»: chi riceve una condivisione è un utente qualsiasi.

- Una tabella può avere più **condivisioni**, per esempio con colonne diverse o utenti diversi. Ogni condivisione ha:
  - un nome facoltativo, che serve ai docenti per riconoscerla; senza nome se ne usa uno generico («Condivisione 2»), e nella modifica un nome vuoto lascia quello attuale;
  - un elenco di **utenti**, che entrano soltanto con un link di invito della condivisione;
  - un elenco di **colonne in lettura** e uno di **colonne in scrittura**. La scrittura comprende la lettura; le colonne calcolate possono essere soltanto in lettura.
- Una colonna che non compare in una condivisione non è visibile a chi la riceve. Le colonne create in seguito restano quindi nascoste finché un docente non le aggiunge. Una colonna eliminata sparisce dalle condivisioni.
- Alla creazione di una condivisione sono preselezionate in lettura tutte le colonne tranne i dati sensibili (email, DSA, DIS), che il docente può comunque aggiungere.
- Un utente presente in più condivisioni della stessa tabella ha l'**unione dei permessi**: per ogni colonna vale il più ampio.
- Chi riceve una condivisione vede **tutte le righe** della tabella, senza filtro. Modifica soltanto le **celle** delle colonne in scrittura, anche quelle scritte da altri. Non aggiunge né elimina righe, non crea, modifica o elimina colonne e non cambia le condivisioni: righe e colonne nuove le chiede ai docenti. In particolare non crea nuovi nominativi.
- Gli inviti sono **monouso** e validi 7 giorni, come per i docenti, con la sola impronta conservata. L'accesso non scade: i docenti rimuovono gli utenti da una condivisione, e ogni utente può abbandonarla.
- I docenti creano, modificano ed eliminano le condivisioni e ne gestiscono utenti e inviti, soltanto dall'interfaccia web con la sessione del browser.
- Chi riceve una condivisione vede il nome e l'anno del corso e il nome della tabella, e nient'altro del corso: niente compiti, scansioni, note, docenti, esercizi o altre tabelle.
- Usa soltanto la **vista predefinita**, con le colonne che può leggere: può ordinare, filtrare, nascondere e spostare colonne, ma non vede le viste salvate dai docenti e non ne salva (23 dicembre 2026). Può **esportare in CSV e PDF** e copiare negli appunti le colonne che legge.
- I suoi **token API** danno lo stesso accesso della sessione del browser (in sola lettura se il token lo è).
- Lo storico registra l'utente che ha modificato le celle.

Una colonna calcolata in lettura può mostrare valori ricavati da colonne nascoste: è una scelta del docente. «Imposta valore…» sulle righe selezionate è ammesso sulle colonne in scrittura.

Realizzazione concordata e implementata il 15 dicembre 2026:

- il controllo «docente del corso» resta invariato per tutte le operazioni; un controllo distinto dell'accesso alla tabella (docente, oppure unione delle condivisioni) è usato soltanto dalle operazioni aperte alle condivisioni: lettura di righe, colonne e vista predefinita, calcolo del filtro, scrittura delle celle (anche su più righe) e anteprima delle formule per il filtro delle viste. Le operazioni nuove restano riservate ai docenti finché non le si apre esplicitamente;
- non c'è un tipo GraphQL separato per le tabelle condivise: le stesse query restituiscono soltanto le colonne leggibili e le loro celle, con le colonne calcolate valutate su tutti i dati. Ogni colonna indica l'accesso dell'utente (`access`: lettura o scrittura) e se è calcolata (`computed`); la formula è mostrata soltanto ai docenti. Cognome, nome, DSA e DIS delle righe diventano facoltativi nel contratto e sono assenti se la colonna non è leggibile;
- `sharedTables` elenca le tabelle condivise con l'utente, con nome e anno del corso; la pagina della tabella è la stessa dei docenti, senza le funzioni di gestione;
- gli inviti delle condivisioni usano la stessa logica di quelli dei docenti (impronta, scadenza, uso singolo) e una pagina di accettazione propria;
- nell'interfaccia i docenti gestiscono le condivisioni da «Condivisioni…» nella pagina della tabella; chi riceve una condivisione trova la tabella in «Tabelle condivise con te» nella pagina iniziale e può uscirne con «Esci dalla tabella».

Le colonne anagrafiche (matricola, cognome, nome, email, DSA, DIS) possono essere condivise soltanto in lettura. Un docente del corso non può accettare l'invito di una condivisione, perché ha già l'accesso completo.

### Note del corso

Deciso e implementato l'11 dicembre 2026 (migrazione `0017`): ogni corso ha un campo di **note** a testo libero, visibile e modificabile soltanto dai docenti del corso, nella sezione «Note» della pagina del corso. Serve per ora a conservare informazioni varie, per esempio le email dei tutor. Il testo è salvato così com'è (fino a 10000 caratteri), senza interpretarlo: può essere scritto in YAML per convenzione, ma Gradient non ne controlla la sintassi. Le modifiche sono registrate nello storico come gli altri dati del corso. Le note non compaiono nell'anteprima degli inviti. Non ci sono informazioni pubbliche del corso, perché per ora niente del corso è visibile a chi non ne è docente, salvo nome, anno e dati del compito mostrati dal link pubblico delle risposte, se attivato. Quando servirà leggere dati strutturati dalle note (per esempio un elenco di tutor) si deciderà come validarli; l'accesso dei tutor passerà comunque dalla condivisione delle tabelle, con inviti, non dalle email scritte nelle note.

L'account viene creato al primo login, indipendentemente dagli studenti valutati, e può avere più **identità di accesso**, ciascuna identificata dalla coppia provider/subject. Nome ed email dell'account sono quelli dell'ultimo accesso, con qualunque identità.

Collegamento automatico per email verificata (deciso e implementato il 13 dicembre 2026, migrazione `0027`, che sostituisce la decisione precedente di tenere sempre separati gli account): al primo accesso con una nuova identità, se esattamente un account ha già un'identità con la stessa email verificata, la nuova identità si aggiunge a quell'account, che si può poi usare indifferentemente con Google o con UniPi; altrimenti si crea un account nuovo. L'unica condizione è che l'email sia verificata: Google la verifica sempre (senza verifica il login è rifiutato), l'email UniPi è quella dell'account istituzionale e vale come verificata, salvo che l'ateneo dichiari esplicitamente il contrario. Il confronto ignora le maiuscole. Se più account hanno la stessa email verificata non si collega nulla. Il collegamento avviene soltanto alla prima comparsa di un'identità: account già esistenti con la stessa email non vengono uniti automaticamente, e un'identità già collegata non cambia account se in seguito cambia email. Non sono previsti scollegamento né unione di account dall'interfaccia. Nella sezione «Docenti» ogni docente mostra i provider con cui può accedere.

Le sessioni durano sette giorni e sono revocabili: il logout invalida la sessione corrente, senza disconnettere l'account Google/UniPi negli altri servizi.

### Token API

Per usare GraphQL da script e programmi ogni utente può creare token API personali dalla pagina «Token API» del menu utente. Decisioni concordate:

- il token agisce come l'utente che lo ha creato e vede soltanto i corsi di cui è docente e i suoi esercizi;
- alla creazione si sceglie fra accesso completo e sola lettura; un token in sola lettura non può eseguire alcuna mutation;
- alla creazione si sceglie la scadenza fra un'ora, 8 ore, un giorno, 7 giorni (31 dicembre 2026), 30 giorni, 90 giorni, un anno o nessuna scadenza; sono proposti un'ora e un nome con data e ora («Agente 31.12.2026 19:05»), e la pagina spiega come usare, consegnare a un agente e revocare un token; ogni token è revocabile in qualsiasi momento;
- il token è mostrato una sola volta alla creazione; Gradient ne conserva soltanto un'impronta e, per ciascuno, nome, permessi, date di creazione e scadenza e l'ultimo utilizzo approssimato all'ora;
- insieme al token si può copiare una frase da incollare a un agente, con indirizzo di Gradient e dell'API, token, permessi, scadenza e indirizzo del codice sorgente su Codeberg (31 dicembre 2026);
- i token si creano, elencano e revocano soltanto dall'interfaccia web dopo il login, non tramite un altro token;
- il logout non revoca i token, che restano validi fino a scadenza o revoca.

La migrazione `0004` ha aggiunto utenti, sessioni e proprietario dei corsi; la migrazione `0016` ha reso il proprietario il primo docente di ogni corso. I corsi precedenti alla `0004` sono conservati senza docenti e non sono visibili a nessun account. La loro assegnazione deve essere esplicita, dopo aver identificato il corso e l'ID dell'utente; non vengono attribuiti automaticamente al primo accesso. Non è ancora presente un pannello amministrativo di gestione o assegnazione.

## Navigazione

Decisa e implementata il 18 dicembre 2026. La barra in alto contiene le breadcrumbs, che sostituiscono le voci «Corsi» ed «Esercizi» e i collegamenti «‹ indietro» in cima alle pagine:

- il primo segmento è il marchio «∇ gradient» con la versione e porta alla dashboard: elenco dei corsi, tabelle condivise con l'utente ed esercizi personali; in futuro anche gli esercizi pubblici;
- l'ultimo segmento è il titolo della pagina, che non ha più un `<h1>`, per lasciare spazio soprattutto alle tabelle; è anche il titolo della scheda del browser («Prova parziale n. 1 · gradient»). I dettagli della pagina (data, luogo e numero di studenti di una tabella, modello e conteggi di un compito, stato di una scansione, tipo di un esercizio) lo seguono nella barra, più piccoli; titolo e dettagli interi si leggono al passaggio del mouse. Sotto la barra resta soltanto la riga dei pulsanti;
- nella pagina della tabella i pulsanti stanno in una sola riga con quelli della vista: Grafici…, il menu «Compiti ▾» (compiti della prova e Nuovo compito…), il menu «Prova ▾» (Nome, data e luogo…, Carica CSV…, Esporta CSV…, Esporta PDF…, Copia…, Condivisioni…, Elimina prova… o Esci dalla prova…), «+ Studente», che mostra la riga di inserimento in fondo alla griglia, altrimenti nascosta, e «+ Colonna»;
- i segmenti intermedi sono cliccabili e si accorciano con «…» sugli schermi stretti, con il nome completo al passaggio del mouse. Il corso compare con nome, corso di laurea (dal 27 dicembre 2026, se indicato) e anno accademico. Dal 25 dicembre 2026 il compito segue la sua prova: per esempio Gradient › Analisi Matematica · Matematica · 2026/27 › Prova parziale n. 1 › Compito; nella pagina di una scansione la prova non compare: Gradient › Corso › Compito › scansione.pdf. Gli esercizi del corso sono Gradient › Corso › Esercizi del corso › Esercizio, quelli personali Gradient › Esercizi personali › Esercizio;
- in una tabella condivisa il corso non è cliccabile, perché chi riceve la condivisione non vede la pagina del corso;
- gli esercizi personali sono raggiungibili anche dal menu utente, insieme ai token API;
- con modifiche non salvate (editor degli esercizi) i segmenti chiedono conferma prima di lasciare la pagina.

## Entità e organizzazione dei dati

- **Utente**: persona che accede all'applicazione.
- **Corso**: una specifica edizione dell'insegnamento, per esempio Analisi 1 nell'anno accademico 2026/27; raccoglie studenti, tabelle e prove. Comprende come campi testuali facoltativi il corso di laurea e l'elenco dei docenti dell'insegnamento, che serve alla pagina pubblica e non dà accesso al corso, e note libere riservate a chi lo gestisce. Le proprietà si cambiano con «Modifica corso» (29 dicembre 2026).
- **Docente del corso**: collega un utente a un corso; un solo ruolo, con gli stessi permessi per tutti i docenti (vedi «Docenti del corso»).
- **Studente**: persona valutata, identificata dalla matricola; non richiede un account utente. Il collegamento a un account è discusso in «Prove e portale pubblico».
- **Tabella**: appartiene a un corso e contiene colonne configurabili; ogni riga rappresenta uno studente del corso. Tabelle diverse possono includere sottoinsiemi diversi di studenti. I collegamenti tra tabelle usano l'identità dello studente, non la posizione della riga.
- **Prova**: un compitino, uno scritto o un orale. Deciso e implementato il 25 dicembre 2026: ogni tabella è una prova (vedi «Prove e portale pubblico»); «tabella» indica la griglia dei suoi studenti.

Non sono previste tabelle con righe arbitrarie: una riga rappresenta sempre uno studente. Fino al 25 dicembre 2026 erano ammesse anche tabelle non corrispondenti a prove d'esame.

Ogni tabella può avere una data facoltativa (senza orario) e un luogo facoltativo. I moduli di creazione permettono di inserirli e l'interfaccia li mostra per la tabella selezionata. I campi testuali aggiuntivi ammettono fino a 200 caratteri; vuoti o composti da soli spazi vengono memorizzati come mancanti. Nella pagina del corso le prove sono in ordine di data, dalla più vecchia; quelle senza data sono in fondo, per nome (29 dicembre 2026). Per una prova orale, che si svolge in più giorni, la data può essere quella del primo orale svolto.

La rappresentazione dei dati descritta in questo file è logica e non impone tipi o strutture specifici del database.

### Prove e portale pubblico

Deciso il 25 dicembre 2026. Sono **implementati** la struttura (migrazione `0030`) e il portale pubblico (migrazione `0031`); i risultati personali, con login, **non ancora**.

#### Struttura

```
Corso
├── Prova «Primo scritto»    data, luogo, studenti e voti (la tabella attuale)
│   ├── Compito «Parte A»    testo, varianti, stampa, scansioni
│   │   └── Elaborati        uno per studente
│   └── Compito «Parte B»
└── Prova «Orale»            nessun compito
```

- la **prova** è la tabella attuale, che cambia nome: non è un'entità nuova accanto alla tabella. Identificativi, condivisioni, viste e storico restano validi. Non ci sono tabelle che non sono prove, quindi non serve distinguerne il tipo;
- ogni **compito** appartiene a una prova, obbligatoriamente; una prova ha zero o più compiti. Un compito nuovo si crea dentro una prova, anche se questa non ha ancora studenti;
- **compito** ed **elaborato** conservano il significato attuale;
- una prova ha una sola data, che vale per tutti i suoi compiti: la data propria del compito si elimina e i fogli stampano quella della prova. Anche il luogo resta della prova;
- la pagina della prova riunisce voti e compiti (menu «Compiti ▾»), in seguito anche la pubblicazione; nome, data e luogo si modificano da «Prova ▾»; la pagina del corso elenca i compiti sotto la loro prova;
- un compito si può spostare in un'altra prova dello stesso corso dalle sue impostazioni;
- nome cambiato soltanto nell'interfaccia e nella documentazione: restano `course_tables` nel database, i nomi GraphQL e gli indirizzi delle pagine;
- la registrazione dei risultati nella tabella resta esplicita;
- una prova che ha compiti non si elimina: prima vanno eliminati i compiti, per non perdere per sbaglio scansioni ed elaborati;
- un compito nuovo prende all'inizio il nome della prova, modificabile: è il titolo stampato sui fogli;
- migrazione: un compito senza tabella riceve una prova nuova con il suo titolo e la sua data; se soltanto il compito ha la data, passa alla prova; se le date di compito e tabella sono diverse, o due compiti della stessa tabella hanno date diverse, la migrazione si interrompe senza modificare nulla ed elenca i casi, che risolve il docente, senza scelte automatiche.

#### Pubblicazione

Il portale elenca senza login i corsi pubblicati. Ogni voce è spenta finché un docente del corso non la attiva:

| Livello | Voci |
|---|---|
| Corso | nome, corso di laurea, anno accademico e docenti, in un'unica voce |
| Prova | nome e data; luogo; risultati personali, con login (non ancora implementati) |
| Compito | testo; soluzioni; risposte giuste per codice |

- se il corso non è pubblicato non si vede nulla di ciò che contiene; toglierlo dal portale nasconde tutto senza perdere le scelte sulle singole voci;
- testo, soluzioni e risposte si pubblicano soltanto su richiesta esplicita del docente, mai in automatico. Se la prova non è certamente passata (senza data, oggi o in futuro) Gradient chiede conferma, senza impedirlo; vale anche per attivare il link delle risposte;
- le pagine sono `/corsi` (elenco dei corsi) e `/corsi/{id}`, con i PDF in `/compiti/{id}/testo.pdf` e `/compiti/{id}/soluzioni.pdf` (indirizzi senza il prefisso `/portale`, decisione del 27 dicembre 2026). La pagina iniziale `/` mostra a tutti lo stesso elenco dei corsi pubblicati, con il titolo «Informazioni pubbliche sui corsi»: sotto i pulsanti di accesso oppure, a chi ha fatto l'accesso, dopo i propri corsi ed esercizi. Si pubblica dalla pagina del corso («Portale pubblico»), dalla prova («Prova ▾», «Pubblicazione…») e dal compito («Per gli studenti»);
- le pagine del portale fanno parte dell'app (decisione del 27 dicembre 2026): stessa barra con il percorso (gradient › Corsi › corso) e, per chi ha fatto l'accesso, il menu utente. La pagina delle risposte per codice `/r/{codice}` resta una pagina minima generata dal server, con la stessa barra senza menu;
- nelle pagine del portale i docenti del corso, se hanno fatto l'accesso, vedono un'icona che porta alla pagina riservata del corso;
- i dati del portale vengono dal contratto GraphQL, sotto l'unico campo `public`, il solo disponibile senza accesso;
- testo e soluzioni si leggono nel browser (27 dicembre 2026), nelle pagine `/compiti/{id}/testo` e `/compiti/{id}/soluzioni`, con un pulsante per scaricare il PDF, che resta la versione di riferimento. La pagina ha gli stessi esercizi, con varianti e risposte nello stesso ordine; i testi che la conversione non rende per intero (disegni, colori, alcuni simboli) vi compaiono come immagini, e se la conversione non riesce resta il PDF;
- i PDF sono gli stessi che scarica il docente, con tutte le varianti e sempre aggiornati alla revisione in uso; le risposte per codice compaiono quando il link `/r/{codice}` è attivo;
- i docenti mostrati sono un testo libero delle proprietà del corso (29 dicembre 2026, migrazione `0032`), indipendente dagli utenti che lo gestiscono; se è vuoto non si mostra nulla. Non c'è una voce a parte per pubblicarlo;
- ai motori di ricerca si chiede di non indicizzare le pagine;
- i risultati personali appartengono alla prova, quindi possono comprendere colonne scelte della tabella, come il voto finale, e valgono anche per gli orali. Hanno controlli di accesso propri, distinti da «docente del corso» e dalle condivisioni;
- i link `/r/{codice}` esistenti restano validi come scorciatoia a un compito;
- per ora ogni docente può pubblicare i propri corsi, senza un elenco di docenti abilitati. Conseguenza accettata: chiunque acceda può creare e pubblicare un corso con nomi qualsiasi.

Proposte non ancora decise:

- mostrare allo studente risposte date, punteggio e ritagli del foglio già conservati (griglia e intestazione), con le risposte giuste soltanto se pubblicate; escludere e segnalare al docente gli elaborati con abbinamento da confermare, fogli da rivedere o studente duplicato;

Questioni aperte:

- come riconoscere lo studente: con l'email verificata dell'account confrontata con quella della riga, oppure con la matricola, se UniPi la fornisce al login (da verificare con un account studente).

Deciso il 25 dicembre 2026: la pagina intera scansionata non si mostra agli studenti e quindi non si conserva.

Situazioni da tenere presenti per il futuro, che per ora non si considerano nel progetto:

- **prove parziali** (compitini): più prove in date diverse durante l'anno che contano tutte insieme come un'unica prova scritta;
- **test settimanali**: prove che non contano per il voto, ma che può essere utile vedere nei dati sintetici del corso.

### Identità degli studenti

Ogni riga ha un **identificatore interno stabile** e rappresenta uno studente anche quando la matricola è temporaneamente sconosciuta. La **matricola è la chiave di collegamento tra tabelle**, non la chiave primaria tecnica della riga. Le righe senza matricola restano indipendenti e non vengono collegate tramite nome e cognome. Inserire una matricola permette di attivare i collegamenti; nella stessa tabella non sono ammesse matricole duplicate, mentre possono esistere più righe senza matricola. Le matricole restano testuali, con gli zeri iniziali.

Una reimmatricolazione con una nuova matricola può essere trattata come uno studente distinto, senza ricostruire l'identità della persona tra matricole diverse.

Nome e cognome sono colonne indipendenti della singola tabella e non costituiscono una chiave di identificazione. Lo stesso studente, identificato dalla stessa matricola, può avere nome o cognome differenti in tabelle e prove diverse. Modificare questi dati in una tabella non li aggiorna nelle altre: non è prevista un'anagrafica condivisa che ne imponga la sincronizzazione.

Non unire automaticamente studenti con matricole differenti sulla base di nome e cognome. Un CSV caricato in una tabella esistente aggiorna queste colonne soltanto nella tabella stessa, per le matricole già presenti (vedi «Caricamento in una tabella esistente»).

## Importazione degli iscritti

Nel workflow descritto per UniPi, gli studenti si registrano agli esami sul sito di ateneo e il docente scarica l'elenco degli iscritti in formato CSV.

L'importazione iniziale è implementata nella pagina del corso, con il pulsante **Importa da CSV**. Caricare il file e controllare l'anteprima. L'applicazione riconosce le intestazioni UniPi anche dopo le righe introduttive; le associazioni delle colonne possono essere modificate prima del salvataggio. È possibile indicare nome, data e luogo della nuova tabella.

Vengono importati matricola, nome, cognome, email e i due flag indipendenti DSA/DIS. Le altre colonne e le informazioni introduttive non vengono memorizzate; le righe non vengono filtrate automaticamente in base alla colonna «Cancellazioni». DSA e DIS possono leggere colonne distinte, «Documentazione studente» o «Note di sistema»: l'associazione automatica cerca le sigle nelle due colonne e privilegia eventuali colonne DSA/DIS esplicite. Sono riconosciuti vuoto/no/off/0, sì/x/on/1 e le sigle DSA/DIS, anche combinate. Valori non riconosciuti vengono segnalati, senza indovinarne il significato. Delle note associate ai flag viene conservato soltanto il valore booleano, non il testo.

Le matricole mancanti producono avvisi ma sono ammesse; duplicati, flag non riconosciuti e lunghezze eccessive bloccano il salvataggio. Le righe con un numero di celle diverso dalle intestazioni non bloccano l'importazione (decisione del 6 dicembre 2026): le celle vuote in più in fondo alla riga, che il sito di ateneo aggiunge per esempio agli studenti con DSA, si ignorano senza avvisi; le celle mancanti si considerano vuote e le celle in più non vuote si ignorano, con un avviso per la riga, perché i valori potrebbero essere spostati. Dopo l'importazione matricola, cognome, nome, email e DSA/DIS si correggono direttamente nella griglia, e le modifiche entrano nello storico. Gli errori indicano la riga del file. Il server ricontrolla tutto il CSV al momento dell'importazione e salva tabella e studenti in una sola transazione: un errore annulla l'intera creazione.

Sono supportati UTF-8 (anche con BOM) e Windows-1252, separatori punto e virgola, virgola, tab e pipe, la direttiva iniziale `sep=`, celle tra virgolette e su più righe. Il limite iniziale è di 2 MiB, 5000 studenti e 100 colonne. L'anteprima mostra al massimo 100 studenti, ma valida tutte le righe.

Il [CSV di esempio](examples/unipi-iscritti.csv), con 14 studenti fittizi, è stato controllato e approvato dal committente per il repository e i test. L'originale non è incluso. Il file caricato viene letto in memoria e non viene conservato né scritto nei log. L'anteprima non richiede accesso al database.

### Caricamento in una tabella esistente

Implementato, con le regole decise il 6 dicembre 2026. Nella pagina della tabella il pulsante **Carica CSV** apre la stessa anteprima, con lo stesso riconoscimento delle intestazioni, la stessa associazione delle colonne e gli stessi controlli dell'importazione iniziale. Il CSV si confronta con la tabella tramite la matricola:

- le matricole assenti dalla tabella diventano nuove righe;
- le righe del CSV senza matricola vengono sempre aggiunte come nuove righe, con avviso: caricare due volte lo stesso file le duplica;
- per le matricole già presenti si aggiornano cognome, nome, email, DSA e DIS, ma solo i campi associati a una colonna del CSV. Un campo associato e vuoto nel CSV svuota il valore nella tabella; per DSA e DIS il vuoto vale no. Le celle delle colonne personalizzate non cambiano;
- gli studenti della tabella assenti dal CSV restano invariati, e si possono rimuovere a mano dalla griglia.

Prima del salvataggio l'anteprima indica quanti studenti saranno aggiunti, aggiornati, lasciati invariati o non presenti nel CSV, ed elenca i campi che cambiano con valore attuale e nuovo (al massimo 100 studenti). Il salvataggio ricontrolla il file e il confronto con la tabella e avviene in una sola transazione: un errore annulla tutto. Gli aggiornamenti sono registrati nello storico. Le altre tabelle del corso non cambiano.

Oltre al caricamento del CSV è possibile aggiungere manualmente studenti e rimuoverli; la modifica dei flag dall'interfaccia resta da implementare.

Selezione delle righe, impostazione di un valore e rimozione (implementate):

- nella griglia si selezionano righe intere con la casella accanto al numero di riga o con Maiusc+Spazio; Maiusc+clic e Maiusc+frecce selezionano un intervallo, Ctrl+A tutte le righe, Esc annulla la selezione. La selezione è temporanea: non si salva, non fa parte della vista e si conserva se cambia l'ordinamento;
- una barra indica quante righe sono selezionate e offre le azioni disponibili: «Imposta valore…» e «Rimuovi dalla tabella», quest'ultima con conferma che elenca gli studenti;
- «Imposta valore…» scrive lo stesso valore in una colonna scelta su tutte le righe selezionate, con le stesse regole dell'inserimento nella singola cella; il valore vuoto svuota le celle (per DSA e DIS vale no), con conferma. È esclusa la matricola, che deve restare distinta tra le righe. È tutto o niente: un valore non valido o una riga non più presente annullano l'operazione. Le modifiche sono registrate nello storico;
- la rimozione elimina le righe e tutte le loro celle soltanto dalla tabella corrente: le righe con la stessa matricola nelle altre tabelle del corso non cambiano. È tutto o niente: se una riga non appartiene più alla tabella non si rimuove nulla. Non è prevista una funzione di annullamento;
- altre azioni sulla selezione (per esempio la copia) e la selezione di intervalli di celle restano proposte da concordare.

Eliminazione di una prova (implementata; dal 25 dicembre 2026 rifiutata se la prova ha compiti): «Elimina prova…» nel menu «Prova ▾», con conferma, elimina la tabella con tutte le righe, le colonne, le celle e le viste, poi torna alla pagina del corso. Le altre prove del corso non cambiano. I compiti si eliminano prima, dalla loro pagina.

## Tabelle delle prove

Ogni prova può avere una propria tabella, con studenti sulle righe e colonne personalizzabili. Le prove possono avere strutture differenti e informazioni specifiche dell'esame.

Le colonne possono rappresentare voti e punteggi dei singoli esercizi, risposte, informazioni testuali, flag e risultati calcolati. Flag separati possono indicare, per esempio, se uno studente era prenotato, presente o ha consegnato.

Per le prove a risposta multipla, un codice compito identifica la variante e permette di determinare le risposte corrette e calcolare il risultato. I dettagli delle regole di correzione restano da definire.

L'interfaccia deve favorire l'inserimento rapido da tastiera e il lavoro su una griglia simile a un foglio di calcolo. Le interazioni precise saranno definite durante la progettazione.

### Grafici dei valori

Implementata il 18 dicembre 2026 con il pulsante **Grafici…** (chiamato «Distribuzione…» fino al 23 dicembre 2026) della pagina della tabella, che apre il grafico di una sola colonna, comprese le calcolate: inizialmente soltanto voto o numero, dal 23 dicembre 2026 di qualsiasi tipo (vedi «Altri tipi»). Il grafico si calcola nel browser dai dati mostrati, senza API e senza librerie di grafici (SVG disegnato dal frontend), quindi funziona anche nelle tabelle condivise, con le sole colonne leggibili.

- Righe: quelle mostrate dalla vista (filtro compreso, come nell'esportazione CSV); se ci sono righe selezionate si può scegliere di usare soltanto quelle (scelta proposta).
- Colonna proposta: quella del primo criterio di ordinamento della vista, se non è anagrafica; altrimenti la prima colonna voto o numero visibile, o in mancanza la prima visibile non anagrafica. Si può scegliere ogni colonna, anche nascosta. La scelta non si salva.
- Classi (colonne voto e numero): valori arrotondati all'intero, a metà per eccesso, con i modificatori applicati (`+` e `-` valgono 1/3), quindi `18-` e `18+` stanno nel 18; una barra per ogni intero dal valore più basso al più alto, esteso fino al massimo della scala se indicato; se gli interi sarebbero più di 40, classi più ampie (2, 5, 10, …). Le lodi hanno barre a parte (`30L`), dopo le altre.
- Colori delle barre come nella griglia, secondo sufficienza e massimo della colonna; senza sufficienza un colore neutro.
- Riepilogo: numero di valori e di righe senza valore (non contate come zero, divise per stato se la colonna voto ne ha), media e mediana (la lode vale 0 in più), minimo, massimo e, se la colonna ha la sufficienza, numero e percentuale dei sufficienti, giudicati sul voto base come i colori della griglia.
- **Classifica** (decisa e implementata il 18 dicembre 2026, selettore «Istogramma | Classifica»): una barra per studente con il valore della colonna, dal più alto a sinistra al più basso, a parità per cognome e nome; sotto l'asse la posizione in classifica, una linea tratteggiata alla sufficienza, un suggerimento con studente, totale e addendi. Le righe senza valore restano fuori. Se la colonna è calcolata e la formula è una somma di colonne voto o numero e costanti, ogni barra è divisa negli addendi del primo livello (per Voto = Quiz + Aperta, con Aperta = Es. 1 + Es. 2: Quiz e Aperta), con colori in ordine fisso, una legenda, le costanti in grigio e gli addendi negativi sotto lo zero. Con ogni altra formula (per esempio una somma riscalata), con più di otto colonne o se un addendo non è fra le colonne leggibili, la barra ha un solo colore, quello della sufficienza come nell'istogramma.
- **Altri tipi** (richiesto e implementato il 23 dicembre 2026; i dettagli sono scelte proposte): testo, codice, flag, DSA, DIS e colonne anagrafiche hanno una barra orizzontale per ogni valore distinto, con numero di studenti e percentuale sulle righe con un valore. I testi si confrontano senza distinguere maiuscole e minuscole né spazi ai bordi, come in «Testo uguale», con la grafia più frequente come etichetta. L'ordine è per frequenza o alfabetico; i flag hanno sempre sì e poi no, e in DSA e DIS la cella vuota vale no. Oltre 40 valori distinti si mostrano i più frequenti e si indica quanti restano fuori. Classifica, media e mediana restano soltanto per voti e numeri.

Proposte non ancora decise: scegliere il livello di scomposizione della classifica, più colonne a confronto (un piccolo istogramma per colonna con assi allineati), ampiezza delle classi scelta dall'utente, scaricamento del grafico in SVG o PNG.

### Storico delle modifiche

Implementato (decisione del 3 dicembre 2026): ogni record modificato o eliminato di corsi, tabelle, righe studente, definizioni delle colonne e celle viene copiato in una tabella di storico del database con:

- tutti i suoi dati prima della modifica o dell'eliminazione;
- data e ora;
- l'utente che ha eseguito l'operazione;
- la tabella del database di provenienza e la chiave del record;
- il corso e la tabella del corso a cui apparteneva;
- l'azione: modifica o eliminazione.

Gli inserimenti non entrano nello storico: il valore attuale è nel record stesso, quello precedente nella voce di storico. Svuotare una cella la elimina, quindi compare come eliminazione; riscrivere lo stesso valore non produce voci. Eliminare una tabella registra tutte le sue celle, righe e colonne e la tabella stessa. Le viste non entrano nello storico. Le voci non vengono cancellate quando si eliminano i record, le tabelle o i corsi. La consultazione dall'interfaccia, il ripristino e i tempi di conservazione restano da concordare.

### Tipi di colonna

Decisioni concordate:

- il tipo voto vale anche per i voti che non usano modificatori, e i punteggi dei singoli esercizi sono colonne di tipo voto, con il tipo di dato descritto più avanti; la configurazione della colonna stabilisce scala e modificatori ammessi. Le quantità che non sono voti, come il numero di risposte esatte, hanno un tipo **numero** distinto (precisazione del 12 dicembre 2026: in precedenza la decisione era stata riportata come divieto di un tipo numerico distinto dal voto);
- le colonne flag, come presente o consegna, hanno tre stati: sì, no e vuoto. Il vuoto rappresenta un dato non inserito e non equivale a «no». Questa regola non si applica a DSA e DIS, dove la cella vuota rappresenta off;
- ogni cella può essere vuota. Il vuoto è il valore mancante, unico per tutti i tipi di colonna: una cella vuota non esiste, mentre una cella presente ha sempre un valore (un flag sì o no, un voto con valore base, un testo non vuoto). Un testo vuoto o composto da soli spazi equivale a una cella vuota. Svuotare una cella significa eliminarla;
- matricola, cognome, nome ed email restano colonne distinte, senza una colonna «studente» unica;
- ogni colonna, comprese quelle anagrafiche e DSA/DIS, può essere nascosta e riordinata. Ordine e visibilità delle colonne e ordinamento delle righe sono una vista: non modificano la tabella, e utenti diversi possono vederla nello stesso momento in modo diverso. Nella vista predefinita si usano l'ordine di creazione delle colonne, tutte visibili, e le righe ordinate per cognome e nome. L'ordinamento delle righe è dato da uno o più criteri, non da un ordine manuale. I valori mancanti restano in fondo in entrambi i versi;
- ordinamento su più colonne (deciso e implementato il 23 dicembre 2026): il pulsante «Ordina», accanto al filtro, mostra i criteri della vista, dal più importante, per esempio «Ordina: Gruppo › Cognome › Nome», e apre un menu per modificarli. Ogni criterio è una scelta fra tutte le colonne, anche nascoste, tranne quelle dei criteri precedenti, con un trapezio che ne indica e inverte il verso (lato corto in alto se crescente); «+ aggiungi…» mette un criterio in fondo. Cambiare o togliere una colonna toglie anche i criteri successivi, invertire il verso li conserva. Il clic su un'intestazione inverte il verso se la colonna è il primo criterio, conservando gli altri, altrimenti ordina soltanto per quella colonna. Nelle intestazioni un trapezio indica il verso e, con più criteri, contiene il numero d'ordine. A parità di tutti i criteri decidono cognome e nome, crescenti, senza che compaiano nella vista;
- viste salvate e vista predefinita (deciso e implementato il 23 dicembre 2026, migrazione `0029`; sostituisce le viste personali salvate a ogni modifica):
  - la **vista predefinita** non ha nome e non si salva: aprendo la tabella mostra tutte le colonne, senza filtro, per cognome e nome;
  - le **viste con nome** appartengono alla tabella e sono comuni a tutti i docenti del corso, che possono crearle, sostituirle, rinominarle ed eliminarle;
  - modificare una vista con nome (ordinamento, filtro, colonne, colori) non la cambia: ciò che si vede diventa la vista predefinita. Ricaricando la pagina le modifiche non salvate si perdono;
  - il menu «Vista» elenca «Tutte le colonne», che riporta alla predefinita iniziale, e le viste salvate; «Salva vista…» salva ciò che si vede con un nome nuovo o, dopo conferma, al posto di una vista esistente (il nome proposto è quello della vista da cui si è partiti);
  - la vista con nome aperta è nell'indirizzo della pagina, quindi si ritrova ricaricando e si può inviare come collegamento a un collega;
  - se un collega sostituisce o elimina la vista aperta, ciò che si vede non cambia e diventa la vista predefinita;
  - nella conversione le viste dei docenti sono diventate comuni, con il nome dell'utente in caso di omonimia; quelle chiamate «Predefinita», che si salvavano da sole, si chiamano «Vista di» seguito dal nome dell'utente; quelle di chi aveva una condivisione sono state eliminate;
- filtro delle righe (deciso e implementato il 12 dicembre 2026, migrazione `0025`): la vista può avere un filtro, una formula sì/no costruita con lo stesso editor delle colonne calcolate (vedi «Colonne calcolate»), per esempio `Gruppo = «B» E Voto < 18`. La vista mostra soltanto le righe in cui la formula dà sì: no e vuoto le escludono. Il filtro si salva con la vista ed è valutato dal server, anche quando non è salvato. Con un filtro attivo il pulsante «Filtro» diventa giallo e mostra il conteggio («Filtro: 38 di 150»); il suo menu contiene la formula in forma leggibile, «Modifica filtro…», «Riapplica» e «Togli il filtro» (23 dicembre 2026, al posto della barra sopra la griglia). Una riga modificata in modo da non soddisfare più il filtro resta visibile finché il filtro non si riapplica (con «Riapplica», riaprendo la vista o ricaricando la pagina), così non scompare mentre la si compila; anche gli studenti aggiunti restano visibili. Selezione, «Seleziona tutti» e Ctrl+A comprendono soltanto le righe visibili, e le righe che il filtro nasconde escono dalla selezione, così «Imposta valore…» e la rimozione non toccano righe che non si vedono. Il filtro non modifica i dati;
- intestazioni raggruppate (decisione del 12 dicembre 2026, implementata): il carattere `|` nel nome di una colonna separa i livelli dell'intestazione, per esempio «Voto|1» o «Quiz|Risposte|Date». Gli spazi intorno al separatore e i pezzi vuoti si ignorano. L'intestazione ha tante righe quanti i livelli della colonna visibile più profonda; senza `|` resta una riga sola. Si uniscono in una cella soltanto colonne consecutive nella vista con lo stesso prefisso completo («Quiz|Risposte|Date» ed «Esame|Risposte|Attese» non condividono «Risposte»); per raggruppare in un altro ordine si cambia l'ordine dei pezzi. L'ultimo pezzo di ogni nome scende fino all'ultima riga, quindi una colonna senza `|` copre tutta l'intestazione, e il `|` divide il nome su più righe anche in una colonna sola. Il gruppo si ricava soltanto dal nome e dall'ordine della vista, senza dati separati; il nome resta intero nella tabella e si rinomina come prima. Ordinamento e menu della colonna stanno nella cella dell'ultimo pezzo. Ogni gruppo è racchiuso da una cornice aperta in basso con gli angoli superiori arrotondati; i lati dei gruppi di primo livello proseguono come linee verticali fino in fondo alla tabella.

Sono implementati i tipi **flag**, **voto**, **numero**, **testo**, **codice** e **data**:

- la colonna voto configura un massimo facoltativo, se ammettere valori sopra il massimo o negativi, una sufficienza facoltativa e i modificatori ammessi tra `+`, `-`, `L`, `R` e `C`, inizialmente nessuno. I voti ammettono fino a quattro cifre decimali;
- stati della colonna voto (decisi e implementati il 18 dicembre 2026): la colonna voto non calcolata elenca, nella sua finestra, gli stati che possono stare in una cella al posto del voto, ciascuno con una parola e un'abbreviazione, per esempio `R` ritirato, `X` respinto, `A` assente; all'inizio nessuno, e la finestra propone questi tre da aggiungere con un clic. Nella cella si scrive l'abbreviazione o la parola, senza distinguere maiuscole e minuscole; si memorizza la parola, nel testo della cella e senza voto, e la griglia mostra l'abbreviazione, con la parola al passaggio del mouse. Ogni altro testo è un errore che elenca gli stati ammessi. Parole e abbreviazioni sono tutte diverse fra loro e non si leggono come voti; uno stato usato in qualche cella non si toglie. Nei calcoli una cella con uno stato vale come vuota (una somma dà vuoto, «È vuoto» dà sì); non ha colore, nell'ordinamento sta dopo i voti e prima delle celle vuote, nell'esportazione CSV esce la parola, nella distribuzione è fra le righe senza valore, contate per stato, e nella registrazione dei risultati di un compito è un valore diverso, sovrascritto soltanto dopo conferma. Da voto a testo o codice gli stati restano come parola; da voto a numero si cancellano, con conferma. Le colonne numero e le colonne calcolate non hanno stati. Per un voto che si conserva ma non conta, rifiutato o congelato, ci sono dal 29 dicembre 2026 i modificatori `R` e `C` (vedi «Modificatori»).
- modificare la scala di una colonna è rifiutato se qualche voto già inserito non la rispetterebbe;
- colori dei voti (deciso il 12 dicembre 2026, migrazione `0024`): nelle colonne voto con la sufficienza lo sfondo della cella va dal verde tenue alla sufficienza al verde pieno al massimo, e sotto la sufficienza dal giallo, appena sotto, al rosso a zero; senza massimo i voti sufficienti hanno un verde intermedio, senza sufficienza nessun colore. Il testo resta nero. I colori si disattivano per colonna nella vista (menu della colonna, «Nascondi i colori»), e allora i voti insufficienti sono scritti in rosso come prima;
- i nomi delle colonne sono unici nella tabella, senza distinzione tra maiuscole e minuscole, in vista delle formule che vi faranno riferimento;
- le colonne anagrafiche e DSA/DIS non si possono eliminare, ma si possono nascondere e rinominare;
- il tipo **numero** (deciso il 12 dicembre 2026) contiene un decimale esatto, fino a quattro cifre decimali, negativi ammessi, senza modificatori, scala, sufficienza né colori; si ordina numericamente e nei calcoli varrà come un voto senza modificatore. Una colonna passa da voto a numero e viceversa senza toccare le celle: da voto a numero soltanto se nessun voto ha un modificatore, e la scala si perde; da numero a voto la colonna parte senza massimo né sufficienza, con i negativi ammessi se ce ne sono. Le colonne voto create prima per i conteggi non sono state convertite automaticamente;
- il tipo **codice** (deciso il 12 dicembre 2026) è per stringhe di simboli che contano carattere per carattere, come risposte, codici compito e sigle: le celle sono testo come nel tipo testo, ma si mostrano a spaziatura fissa, centrate, e si ordinano carattere per carattere, senza le regole della lingua. Anche la matricola si mostra così, pur restando una colonna anagrafica. Nelle colonne voto, numero, flag, DSA/DIS, codice e matricola valori e titoli sono centrati. Una colonna passa da testo a codice e viceversa, nella finestra della colonna, senza toccare le celle. Le colonne di testo create prima non sono state convertite automaticamente.
- il tipo **data** (deciso e implementato il 29 dicembre 2026) contiene un giorno, senza orario, per esempio la data dell'orale. Si scrive giorno, mese e anno separati da punto, barra o trattino (`16.7.2026`, `16/7/26`), sempre con il giorno prima del mese, oppure in formato ISO, e si mostra come `16.7.2026`; date inesistenti o senza anno sono un errore. Si ordina cronologicamente, esce nelle esportazioni come nella griglia e nei grafici ha una barra per giorno, anche in ordine di data. Una colonna passa da testo o codice a data e viceversa: i testi che non si leggono come date si cancellano, con conferma. Nelle formule una data si può usare in «È vuoto», «Testo» e «Concatena», quindi un filtro su un giorno è `TESTO(Data orale) = «16.7.2026»`; non ci sono date calcolate, né confronti (prima di, dopo di) o differenze fra date, che restano una possibile estensione;
- conversione fra numeri e testi (decisa e implementata il 18 dicembre 2026): nella finestra della colonna una colonna voto o numero diventa testo o codice e viceversa, e le celle si riscrivono tramite l'ORM, con lo storico. Un numero diventa il suo testo con il punto come separatore decimale e il modificatore attaccato (`7.5`, `28+`, `30L`); una colonna calcolata diventa il suo risultato, fissato, arrotondato a quattro decimali, e perde la formula. Un testo diventa un voto o un numero se si legge come tale, con il punto o la virgola, `30 e lode` compreso; gli altri testi si cancellano. Da testo a voto la scala parte senza massimo né sufficienza, con i modificatori e i negativi presenti. Se la conversione perde qualcosa, cioè quella inversa non riporterebbe lo stato di prima (valori cancellati o scritti diversamente, formula o scala del voto perse, arrotondamenti), la finestra ne mostra il riepilogo e chiede conferma. Una colonna usata da una formula cambia tipo soltanto se la formula la accetta ancora; il filtro di una vista che non vale più si ignora. Flag e colonne anagrafiche non cambiano tipo.

Il valore numerico dei modificatori nei calcoli è una proprietà della colonna voto, non della formula (deciso il 12 dicembre 2026): per ora è fisso, `+` e `-` valgono un terzo di punto e la lode zero, e potrà diventare configurabile nella colonna.

### Compiti a risposta multipla

Decisioni concordate, non ancora implementate:

- Gradient gestisce anche la preparazione dei compiti a risposta multipla, compresi testi e stampa;
- i testi di esercizi e risposte si scrivono in [Typst](https://typst.app/), che produce anche la versione stampabile;
- ogni codice compito determina la permutazione degli esercizi, la permutazione delle risposte di ciascun esercizio e la variante scelta per ciascun esercizio;
- deve essere possibile importare compiti e chiavi di correzione da altri sistemi. Il formato dei dati di importazione ed esportazione è definito da Gradient.
- si possono generare sia compiti personali, uno per studente della tabella con nome e matricola, sia un numero scelto di compiti anonimi; la modalità si sceglie per ciascuna prova;
- le risposte degli studenti si possono importare dalla lettura ottica di fogli risposte stampati da Gradient e anche inserire o correggere a mano nella griglia;
- lo schema di punteggio (risposta giusta, sbagliata, vuota) è unico per tutti gli esercizi del compito;
- gli esercizi, con le loro varianti, stanno in un archivio riutilizzabile; il compito ne conserva una copia fissa, così le modifiche all'archivio non alterano compiti già generati. È deciso il passaggio a revisioni immutabili, descritto in «Revisioni degli esercizi e contenitori».
- ogni variante di esercizio ha esattamente una risposta corretta; lo studente ne indica una sola oppure nessuna.
- il compito appartiene al corso e può essere preparato prima che esista la tabella della prova. Deciso il 12 dicembre 2026: ogni compito va collegato a una tabella della prova, scelta nelle impostazioni del compito; i suoi studenti sono i candidati per i fogli dei codici anonimi nella lettura ottica. Il collegamento è facoltativo per i compiti esistenti e diventa necessario per l'abbinamento; dal 25 dicembre 2026 ogni compito appartiene a una prova fin dalla creazione (vedi «Prove e portale pubblico»). Una tabella si collega inoltre a un compito tramite le colonne risposte e codice compito, e può collegarsi a più compiti, per esempio parti corrette separatamente. I compiti personali si generano per gli studenti di una tabella scelta al momento della generazione, legando il codice alla matricola.

Proposta approvata nelle linee generali, con dettagli da definire durante l'implementazione:

- l'esercizio dell'archivio ha una o più varianti, ciascuna con testo Typst, opzioni di risposta e indice della risposta corretta;
- il compito contiene la copia degli esercizi scelti, l'intestazione, lo schema di punteggio e le opzioni di generazione;
- ogni codice compito memorizza esplicitamente, per ogni posizione del foglio, esercizio, variante e permutazione delle risposte, anziché un seme casuale; può essere associato a uno studente o anonimo. La chiave di correzione si ricava da questi dati;
- nella tabella della prova: colonna codice compito, colonna risposte (stringa per studente, per esempio `BD-AC`, con `-` per la risposta vuota) e colonna del punteggio. Deciso il 12 dicembre 2026: il punteggio è un voto scritto nella tabella quando i risultati vengono registrati, non un valore ricalcolato; una volta registrato non cambia da solo se cambiano risposte, chiave o schema di punteggio, e i docenti hanno la responsabilità di registrarlo di nuovo dopo una modifica. Il punteggio si può anche cambiare a mano nella griglia, senza correggere gli esercizi. Deciso lo stesso giorno: la scrittura nella tabella è esplicita, con un comando del docente («Registra nella tabella») e non automatica; gli studenti dei fogli assenti dalla tabella si possono aggiungere come nuove righe con i valori letti dalla scansione, previa conferma; i punti degli esercizi a risposta aperta si inseriscono a mano dai docenti in colonne voto. Nella registrazione le celle vuote si scrivono; le celle già compilate con un valore diverso si sovrascrivono soltanto dopo la conferma del docente, mentre quelle con lo stesso valore restano invariate. La tabella resta indipendente dalle informazioni del compito: la registrazione vi copia valori, che restano anche se il compito viene eliminato, e i punteggi si calcolano soltanto registrando dalla scansione, non ricalcolandoli da codice e risposte della tabella. Colonne di destinazione (deciso lo stesso giorno): la registrazione propone, come l'importazione CSV, un'associazione tra i dati della scansione e le colonne della tabella. I dati sono codice, risposte e risposte attese, cioè le risposte giuste del codice (colonne codice, nuove dal 12 dicembre 2026; si possono scegliere anche colonne testo esistenti), punteggio e numero di risposte esatte, sbagliate e vuote (colonne numero dal 12 dicembre 2026; si possono scegliere anche colonne voto esistenti); per ciascuno si sceglie una colonna esistente del tipo giusto, una nuova colonna con un nome proposto e modificabile («Codice», «Risposte», «Risposte attese», «Punteggio», «Esatte», «Sbagliate», «Vuote», con il titolo del compito se il nome esiste già) oppure nessuna, e allora il dato non si registra. Le colonne create sono colonne ordinarie della tabella. Il compito ricorda le colonne usate per proporle alla registrazione successiva; la tabella non ne dipende. Per gli studenti aggiunti si scrivono anche cognome, nome e matricola letti, correggibili nell'anteprima. I punteggi dei singoli esercizi non si registrano;
- formato JSON versionato `gradient-compito` con esercizi, varianti e codici, in cui i testi sono facoltativi per importare soltanto struttura e chiavi; formato CSV `codice;matricola;risposte` per le risposte lette otticamente;
- stampa tramite un documento Typst compilato dal backend in PDF: compiti e fogli risposte leggibili otticamente;
- anche gli esercizi sono indipendenti dal compito: stanno nell'archivio e il compito ne copia quelli scelti.
- l'archivio degli esercizi appartiene all'utente ed è usabile in tutti i suoi corsi; la condivisione con altri utenti resta da progettare. Per ora un esercizio ha un titolo e si ritrova con una ricerca testuale, senza etichette o cartelle;
- i testi Typst sono compilati dal backend con il pacchetto Python `typst`, in SVG per l'anteprima e in PDF per la stampa.
- i testi possono importare soltanto pacchetti Typst di un elenco approvato, inclusi nel repository e nell'immagine: il server non scarica pacchetti durante l'uso e rifiuta gli import non ammessi. La compilazione usa soltanto i font inclusi in Typst, così il risultato è lo stesso in sviluppo e in produzione.

È implementato l'archivio degli esercizi («Esercizi personali», dalla dashboard o dal menu utente):

- ogni esercizio ha un titolo e da 1 a 20 varianti; ogni variante ha un testo e da 2 a 10 risposte, in Typst, e una risposta corretta. Testo e risposte non possono essere vuoti;
- l'anteprima di ogni variante si aggiorna durante la scrittura e indica la risposta corretta; gli errori Typst indicano il campo (testo o risposta) e la riga;
- l'esercizio si salva anche se l'anteprima contiene errori Typst;
- la ricerca considera titolo, testi e risposte; più parole devono comparire tutte;
- salvare un esercizio con modifiche ne crea una nuova versione, che sostituisce la precedente nell'archivio; «Togli dall'archivio» rimuove l'esercizio dall'archivio senza modificare i compiti che lo usano. La pagina dell'esercizio elenca le versioni visibili, con anteprima, autore, data e compiti che le usano.

È implementata la preparazione del compito (sezione «Compiti» della pagina del corso):

- il compito ha un titolo, una data facoltativa senza orario, un tempo a disposizione facoltativo in minuti e uno schema di punteggio per risposta giusta, sbagliata e vuota, predefinito 1, 0, 0; i punteggi sono decimali esatti, anche negativi, e restano modificabili dopo la generazione delle varianti;
- gli esercizi si aggiungono scegliendoli dagli esercizi del corso o dall'archivio personale: il compito usa la versione attuale, che non cambia se l'esercizio d'archivio viene poi modificato o tolto. Un esercizio compare al più una volta per compito. Se esistono versioni più recenti visibili il compito lo segnala; «Versioni» permette di scegliere quale versione usare e «Ritocca» crea una versione modificata soltanto per il compito, senza cambiare l'archivio;
- gli esercizi del compito hanno un ordine di riferimento, modificabile, e si possono rimuovere senza toccare l'archivio;
- per ogni esercizio si può scegliere «risposte in ordine fisso»: le risposte non vengono permutate, per esempio quando l'ultima è «nessuna delle precedenti»;
- le varianti del compito (vedi «Varianti ed elaborati», implementata il 13 dicembre 2026) hanno codici numerici a partire da 101; le nuove varianti prendono i codici liberi più bassi, compresi quelli di varianti inutilizzate eliminate;
- per ogni variante vengono scelti casualmente l'ordine degli esercizi, la variante di ciascun esercizio e la permutazione delle risposte. Le varianti degli esercizi sono distribuite in modo bilanciato tra le varianti del compito di una stessa generazione;
- le varianti personali si generano per gli studenti della tabella collegata al compito (deciso il 12 dicembre 2026: non si sceglie più la tabella alla generazione; senza tabella collegata le varianti personali sono disabilitate e la pagina suggerisce di collegarla, mentre quelle anonime restano disponibili), una per riga, copiando matricola, cognome e nome. Gli studenti senza matricola ricevono comunque una variante, con un avviso; quelli che ne hanno già una nel compito vengono saltati, così si possono aggiungere studenti iscritti in seguito. Le varianti anonime si generano in numero scelto, fino a 500 per volta;
- la pagina del compito mostra quante varianti ci sono e quante sono inutilizzate; su richiesta, l'elenco con studente previsto, chiave di correzione (le lettere corrette nell'ordine del foglio), composizione e stato;
- con varianti in uso (con elaborati) gli esercizi del compito non si possono aggiungere, togliere o riordinare, né si può cambiare l'ordine fisso delle risposte; se le varianti sono tutte inutilizzate queste modifiche sono ammesse, previa conferma, ed eliminano le varianti, da generare di nuovo;
- deciso e implementato il 12 dicembre 2026, per correggere un errore scoperto dopo la prova (per esempio la risposta giusta segnata male in una variante): anche con varianti in uso «Ritocca» e «Versioni» restano disponibili, purché la nuova versione vada bene per le varianti del compito con elaborati. Deciso il 15 dicembre 2026, al posto della richiesta di stesso tipo, stesso numero di varianti e stesso numero di risposte in ogni variante: il controllo è per singola variante del compito, che resta valida se l'esercizio ha lo stesso tipo e la variante dell'esercizio che usa esiste ancora, con lo stesso numero di risposte. Si possono quindi aggiungere varianti in fondo (le varianti già generate non le usano) e, per la variante unica senza codice, che usa soltanto la prima variante di ogni esercizio, nessuna modifica di un esercizio aperto che resta aperto la invalida. Le varianti dell'esercizio contano per posizione: con varianti generate l'interfaccia le aggiunge e le toglie soltanto in fondo. Possono cambiare titolo, testi, risposte, risposta giusta, soluzioni e punteggio degli esercizi aperti. Le varianti del compito conservano soltanto variante dell'esercizio e ordine delle risposte, mentre chiave, punteggi degli elaborati, link pubblico e foglio con il QR si ricavano dalla versione in uso, e quindi seguono la correzione. L'interfaccia avvisa e chiede conferma: i fogli già stampati o consegnati non cambiano e, ristampando, i fogli nuovi sono diversi. La griglia delle risposte del foglio A4 precede i testi, quindi le coordinate registrate per la lettura ottica non dipendono dai testi.

Deciso e implementato l'11 dicembre 2026 (migrazione `0018`): il docente può attivare dalla pagina del compito, sezione «Per gli studenti» (fino al 16 dicembre 2026 «Risposte per gli studenti»), un **link pubblico con le risposte giuste**:

- il link ha la forma `/r/{codice}`, con un codice facile da digitare sul cellulare e da dettare (deciso il 12 dicembre 2026): cinque sillabe consonante-vocale in minuscolo, per esempio `dalimorefu`, con le sole consonanti b, d, f, l, m, n, p, r, s, t, v, z, così non serve cambiare tastiera né usare le maiuscole; le maiuscole sono comunque accettate;
- chi apre il link, anche senza login, inserisce un codice compito e vede le lettere giuste nell'ordine del foglio, numerate come le domande stampate; gli esercizi aperti non compaiono. La pagina mostra corso, anno accademico, titolo e data del compito, ma non testi, punteggi o dati degli studenti, neanche per i codici personali;
- deciso il 12 dicembre 2026 (migrazione `0019`): il link si crea («Crea link») disattivato e il suo codice non cambia attivandolo o disattivandolo, così il flusso tipico è creare il link, stampare il foglio con il QR, svolgere la prova, attivare il link e mostrare il QR. Un link disattivato risponde come un link inesistente. «Elimina link» toglie il codice: il vecchio indirizzo e il QR stampato non funzionano più, e si può creare un nuovo link con un codice diverso. Il codice del link è conservato in chiaro, perché il docente deve poterlo rivedere, dettare e stampare; è responsabilità del docente attivarlo soltanto a prova conclusa;
- «Scarica QR (PDF)», disponibile anche con il link disattivato, produce un solo foglio A4: corso, anno, titolo e data del compito, un codice QR grande con l'indirizzo da digitare (senza `https://`) e le istruzioni, e sotto, più in piccolo, l'elenco codice compito → risposte giuste, con le lettere a gruppi di cinque, senza nomi degli studenti. Il QR è il più grande possibile mantenendo l'elenco leggibile; nella stessa pagina stanno 300 codici con 20 domande (QR di circa 12 cm) o con 30 domande (circa 9 cm); se l'elenco non sta, il PDF è rifiutato. Il foglio contiene le soluzioni e va mostrato soltanto a prova conclusa;
- la parte del link compare se il compito ha varianti con codice e almeno un esercizio a risposta multipla, oppure se il link esiste.

Deciso e implementato il 16 dicembre 2026, senza migrazione: la sezione «Per gli studenti», presente in ogni compito con almeno un esercizio, offre anche due PDF da distribuire, per chi ha svolto il compito e come materiale per esercitarsi negli anni successivi:

- **«Soluzioni (PDF)»**: A4, in testa corso, anno accademico, data e titolo del compito, «Soluzioni» e, se il compito ha esercizi a risposta multipla, lo schema di punteggio; poi tutti gli esercizi nell'ordine del compito, senza le permutazioni dei codici, numerati («Esercizio 1») senza il titolo interno, con il punteggio degli esercizi aperti se indicato. Ogni esercizio comprende **tutte le varianti** della revisione in uso nel compito (quindi anche le correzioni fatte con «Ritocca»), etichettate «Variante 1, 2…» soltanto se sono più di una; nella risposta multipla le risposte sono mescolate (salvo gli esercizi con ordine fisso delle risposte), con la lettera della giusta annerita (fino al 17 dicembre 2026 erano nell'ordine scritto); negli esercizi aperti segue la soluzione, se inserita, altrimenti soltanto il testo;
- **«Testo esercizi (PDF)»** (fino al 17 dicembre 2026 «Esercizi per esercitarsi»): lo stesso documento, intitolato «Testo esercizi», senza soluzioni e senza risposta giusta segnata, con le risposte nello stesso ordine delle soluzioni, che fanno quindi da chiave del testo (17 dicembre 2026); il mescolamento è ricavato dal compito, quindi due download danno lo stesso PDF;
- nessun codice, nome di studente o corrispondenza codice → variante; i PDF valgono per ogni modello di stampa, anche per compiti misti, non richiedono varianti né le creano, e non registrano stampe; nessuna scelta di esercizi o varianti da includere;
- **«Soluzioni (Typst)»** e **«Testo esercizi (Typst)»** (17 dicembre 2026): il sorgente Typst degli stessi documenti in uno ZIP da compilare con Typst, come «Scarica Typst» per i fogli del compito, per ritoccarli prima di distribuirli.
- i nomi dei file scaricati (PDF, ZIP e i file al loro interno) iniziano con la data del compito in formato inverso, se indicata (`2027-01-20-primo-scritto-soluzioni.pdf`), così in un elenco sono in ordine cronologico e i sorgenti di compiti diversi possono stare nella stessa cartella; il CSV esportato da una tabella inizia allo stesso modo con la data della tabella (17 dicembre 2026).

Proposta non ancora decisa: la stessa stampa dagli «Esercizi del corso» o dall'archivio personale, per raccogliere materiale di più compiti.

È implementata la stampa («Scarica PDF» nella pagina del compito), con un unico PDF per tutte le varianti (o soltanto le inutilizzate, con «Solo inutilizzate»):

- ogni variante occupa **un solo foglio A4, stampato solo fronte**, per risparmiare carta: intestazione, griglia delle risposte e domande stanno nella stessa facciata;
- in alto corso, anno accademico, data facoltativa del compito e titolo; sotto, cognome, nome e matricola, già stampati nei compiti personali e da compilare a mano in quelli anonimi;
- a destra il codice in chiaro e, sotto, lo stesso codice in caselle già annerite, una colonna per cifra con le caselle da 0 a 9;
- prima della griglia delle risposte sono stampati il tempo a disposizione, se indicato, e i punteggi, nella forma «Risposta giusta 2 punti, sbagliata 0 punti, vuota 1 punto»;
- la griglia delle risposte ha una colonna per domanda e una riga per lettera, con una casella per ciascuna risposta della variante stampata: l'altezza dipende soltanto dal numero massimo di risposte. Accanto alla griglia sono stampate le istruzioni per annerire e correggere le risposte; se le domande non stanno in una riga lasciando spazio alle istruzioni (circa 22), la griglia va a capo in righe di lunghezza bilanciata. Quattro quadrati neri, a 7 mm dai bordi, fanno da riferimento per la lettura ottica;
- segue l'intestazione facoltativa del compito, un testo Typst modificabile nelle impostazioni, per esempio con le istruzioni;
- le domande seguono su due colonne, nell'ordine del codice, separate da una riga orizzontale, con le risposte etichettate A, B, C… nell'ordine permutato. Un esercizio non viene diviso tra le colonne, salvo che sia più alto di una colonna;
- per i compiti A3 nel formato «A3 già imposto», la casella «Retro capovolto» ruota di 180° il retro di ogni foglio, per le stampanti che lo stampano capovolto qualunque lato di rilegatura si scelga (come il server di stampa del dipartimento). Il browser ricorda la scelta. Vale anche per «Scarica Typst»;
- «Scarica Typst» scarica il sorgente dello stesso PDF in un file ZIP, da modificare e compilare con Typst (`typst compile` sul file `.typ` principale, istruzioni nel file `LEGGIMI`); per la lettura ottica valgono le posizioni delle caselle registrate nelle varianti dall'ultimo PDF scaricato da Gradient, quindi i fogli stampati da un sorgente modificato possono non essere leggibili;
- se il compito di almeno una variante non sta nel foglio, il PDF non viene prodotto e il messaggio elenca i codici interessati; gli errori Typst indicano esercizio, variante e campo, oppure l'intestazione.

Il modello di stampa descritto sopra è quello «A4 risposta multipla». Ogni compito sceglie il proprio modello di stampa nelle impostazioni; i modelli non sono ancora personalizzabili.

### Esercizi a risposta aperta e modelli di stampa

Decisioni concordate il 6 dicembre 2026, implementate:

- l'archivio contiene due tipi di esercizio, **a risposta multipla** e **a risposta aperta**. Il tipo si sceglie alla creazione («+ Risposta multipla», «+ Risposta aperta») e si può cambiare in seguito: il cambio è una modifica come le altre e crea una nuova versione, conservando il testo delle varianti e togliendo risposte o soluzioni (con conferma se non sono vuote). Anche il ritocco per un compito può cambiare il tipo. L'elenco si può filtrare per tipo;
- l'esercizio aperto ha un titolo, un punteggio massimo facoltativo (decimale, maggiore di zero) e da 1 a 20 varianti; ogni variante ha un testo Typst obbligatorio e una soluzione Typst facoltativa, entrambi con anteprima. La soluzione non viene stampata nel compito; la ricerca la considera;
- un compito può contenere esercizi dei due tipi. Nella composizione dei codici si permutano soltanto gli esercizi a risposta multipla e le loro risposte; gli esercizi aperti seguono nell'ordine del compito, con la variante scelta dal codice in modo bilanciato. La chiave di correzione e la lettura ottica considerano soltanto le domande a risposta multipla: gli esercizi aperti non hanno caselle;
- la copia nel compito conserva tipo, punteggio e soluzioni;
- il modello di stampa del compito è «A4 risposta multipla» (predefinito) oppure uno di quelli a esercizi aperti: «A3 due esercizi aperti» e, dal 31 dicembre 2026, «A3 tre esercizi aperti», «A4 due esercizi aperti», «A4 quattro esercizi aperti in due parti» e «A4 elenco di domande aperte», e dal 2 gennaio 2027 «A3 quattro esercizi aperti in due parti». Il modello A4 risposta multipla rifiuta la stampa se il compito contiene esercizi aperti; gli altri richiedono esattamente il numero indicato di esercizi aperti (almeno uno per l'elenco) e nessuno a risposta multipla. Le scansioni non si applicano ai modelli a esercizi aperti, la cui pagina non mostra la sezione della lettura ottica.

Il modello **A3 due esercizi aperti** stampa per ogni codice un A3 fronte-retro da piegare a metà, cioè quattro facciate A4:

- pagina 1: in testa corso, data, titolo, cognome, nome e matricola (stampati nei compiti personali, da compilare negli altri), il codice se c'è, il tempo a disposizione e l'intestazione facoltativa del compito per brevi istruzioni, tutto dentro un riquadro (dal 2 gennaio 2027, in tutti i modelli a esercizi aperti, al posto di una riga orizzontale sotto l'intestazione, che si confondeva con quelle da compilare); il resto è spazio per lo svolgimento dell'esercizio 2;
- pagina 2: «Esercizio 1», con il punteggio se indicato (per esempio «Esercizio 1 (8 punti)»), e il testo; lo svolgimento prosegue nella pagina 3;
- pagina 4: «Esercizio 2» con punteggio e testo; lo svolgimento prosegue nella pagina 1;
- ogni pagina riporta in basso il codice, se c'è, e il numero di pagina;
- i codici sono facoltativi: con le varianti con codice, personali o anonime come per la risposta multipla, si stampa un libretto per variante; senza codici si stampa un solo libretto uguale per tutti, con la prima variante di ogni esercizio: la prima stampa crea la variante unica senza codice, i cui elaborati si creano dalla tabella o a mano;
- alla stampa si sceglie il formato: **A3 già imposto**, due pagine A3 orizzontali per codice (fronte con le pagine 4 e 1, retro con le pagine 2 e 3, da stampare fronte-retro sul lato corto), oppure **quattro pagine A4 in ordine**, lasciando l'impaginazione a libretto alla stampante;
- se un testo non sta nella sua pagina il PDF non viene prodotto e il messaggio indica la pagina.

Il modello **A3 tre esercizi aperti** (31 dicembre 2026) usa lo stesso libretto, con gli stessi codici facoltativi e formati di stampa: la pagina 1 ha l'intestazione e, sotto, spazio per continuare gli svolgimenti; le pagine 2, 3 e 4 hanno un esercizio ciascuna, nell'ordine del compito.

Il modello **A4 due esercizi aperti** (31 dicembre 2026) stampa per ogni codice un A4 fronte-retro: sul fronte l'intestazione e l'esercizio 1, sul retro l'esercizio 2, ciascuno con lo spazio rimanente della facciata per lo svolgimento. Non c'è scelta del formato né «Retro capovolto»; i codici sono facoltativi come negli altri due.

Il modello **A4 quattro esercizi aperti in due parti** (31 dicembre 2026) serve alle prove in cui gli studenti svolgono la prima parte, la consegnano, fanno una pausa e poi ricevono la seconda. Stampa per ogni codice due A4 fronte-retro autonomi: «Prima parte» con gli esercizi 1 (fronte) e 2 (retro), «Seconda parte» con gli esercizi 3 e 4. Ciascun foglio ha tutta l'intestazione: corso, data, titolo con il nome della parte, cognome, nome, matricola, codice se c'è, tempo e intestazione del compito. Il tempo a disposizione del compito vale per ciascuna parte ed è stampato come «Tempo a disposizione per questa parte». Il PDF contiene prima i fogli della prima parte di tutti i codici e poi quelli della seconda, così i due pacchi sono già divisi. È un solo compito: testo e soluzioni hanno un unico PDF, un'unica pubblicazione e la numerazione da 1 a 4. I codici sono facoltativi come negli altri modelli a esercizi aperti.

Il modello **A3 quattro esercizi aperti in due parti** (2 gennaio 2027) è la versione con più spazio del precedente: le due parti, consegnate separatamente, sono due libretti A3 invece di due A4. Ogni libretto è disposto come nel modello A3 due esercizi aperti, con tutta l'intestazione e il nome della parte: la prima parte ha gli esercizi 1 e 2 e le pagine da 1 a 4, la seconda gli esercizi 3 e 4 e le pagine da 5 a 8. Intestazione, tempo, codici e ordine del PDF (prima tutti i libretti della prima parte, poi quelli della seconda) sono come nel modello A4 in due parti; formato di stampa e «Retro capovolto» come negli altri modelli A3.

Il modello **A4 elenco di domande aperte** (31 dicembre 2026) stampa per ogni codice l'intestazione e, di seguito, tutti gli esercizi aperti del compito, da uno in su, senza spazio per le risposte, che si scrivono su altri fogli. Se le domande non stanno sul fronte continuano sul retro, senza dividere una domanda tra le facciate salvo che sia più alta di una facciata; se non bastano le due facciate il PDF non viene prodotto. Se almeno una variante usa il retro, le altre hanno il retro vuoto, così la stampa fronte-retro resta allineata. I codici sono facoltativi come negli altri modelli a esercizi aperti.

Restano rinviati un modello A3 più generale (da uno a quattro esercizi, eventualmente misti) e la stampa di compiti misti. Le soluzioni si stampano dalla sezione «Per gli studenti» (vedi sopra, 16 dicembre 2026).

Se si cambia la prova del compito dopo aver generato varianti personali (deciso il 12 dicembre 2026), le impostazioni lo segnalano ma lo consentono: le varianti già generate restano con i dati copiati e le nuove sono per gli studenti della nuova tabella che non ne hanno una. Il termine «tabella» resta anche per le tabelle collegate ai compiti: «valutazione» sarebbe meno chiaro per tabelle senza voti, come gli iscritti. Resta da definire per i passi successivi l'eventuale posizione fissa di singoli esercizi nel foglio.

### Revisioni degli esercizi e contenitori

Decisioni concordate il 3 dicembre 2026, implementate il 6 dicembre per contenitore personale e del corso. Rispondono a tre esigenze: riusare un esercizio con piccole modifiche specifiche, sapere se e dove un esercizio è stato usato, e proporre esercizi tra più docenti. Il modello si ispira a git: revisioni immutabili come i commit, riferimenti come i rami.

- **revisione** (`revision`): contenuto immutabile dell'esercizio (titolo e varianti, ciascuna con testo, risposte e risposta corretta), autore, data e revisione padre facoltativa, cioè quella da cui è stata ottenuta modificandola. Una revisione senza padre è una radice. Le revisioni formano alberi, con la radice in alto: salire porta agli antenati (versioni precedenti), scendere alle discendenti (versioni ricavate dopo); le foglie sono le revisioni senza figli. Ogni revisione conosce soltanto il proprio padre;
- **contenitore** (`container`): ha un criterio di accesso per gli utenti e un elenco di **riferimenti**. Un riferimento è un puntatore a una revisione dentro un contenitore, come un ramo di git. Le revisioni non appartengono a nessun contenitore: ogni riferimento di un contenitore è una voce del suo archivio;
- contenitori previsti: personale (soltanto il suo utente), pubblico (tutti gli utenti) e del corso (i docenti del corso). Chi accede a un contenitore può fare tutto sui suoi riferimenti: aggiungerne, toglierne, modificare gli esercizi, collegarli ad altri contenitori a cui accede. Chi mostra un esercizio ad altri accetta che possano mostrarlo a loro volta;
- **modificare** un esercizio tramite un riferimento crea una revisione figlia e sposta su di essa quel solo riferimento; gli altri riferimenti alla revisione di partenza non cambiano. Non esiste una clonazione distinta: collegare un esercizio a un altro contenitore non copia nulla, e la copia avviene soltanto alla prima modifica, nel contenitore del riferimento usato;
- **visibilità**: un utente vede una revisione se è raggiungibile salendo da un riferimento visibile, cioè di un contenitore a cui accede o di un compito che può vedere. Mostrare un esercizio mostra quindi anche tutte le sue versioni precedenti. Togliere un riferimento non elimina revisioni: le rende irraggiungibili da lì. Non c'è eliminazione di revisioni, che restano disponibili ai compiti che le usano;
- ciò che non è visibile non deve trapelare in nessuna forma: contenuti, conteggi, avvisi, utilizzi e legami si calcolano soltanto sulle revisioni visibili all'utente. Il server filtra sempre prima di rispondere;
- **compito**: ogni esercizio del compito è un riferimento a una revisione, nel contenitore del corso del compito, con ordine e risposte in ordine fisso. Aggiungere un esercizio al compito non copia niente. Ritoccarlo per il compito crea una revisione figlia visibile soltanto a chi vede il contenitore del corso, non a chi vede l'esercizio di partenza (per esempio nel contenitore pubblico): così non si rivela che un esercizio noto sarà usato. Se l'esercizio di partenza riceve revisioni più recenti visibili, il compito propone di aggiornare il riferimento; con un ritocco proprio, il docente sceglie quale revisione usare, senza fusioni automatiche. Con codici generati il riferimento del compito può passare soltanto a revisioni con la stessa struttura (tipo, numero di varianti e di risposte per variante);
- non c'è una versione corrente: le foglie visibili sono alla pari, la più recente fa da anteprima. Aprendo un esercizio si vede l'albero visibile: gli antenati della revisione aperta e le discendenti visibili, con autori, date e compiti che le usano;
- **utilizzo**: un esercizio è usato in un compito se un riferimento del compito punta alla revisione o a una sua discendente. Ognuno vede soltanto gli utilizzi nei compiti che può vedere;
- le relazioni tra revisioni si ricavano da `parent_id` con query ricorsive (`WITH RECURSIVE`). Un identificativo della radice memorizzato in ogni revisione sarebbe soltanto un'ottimizzazione, ridondante, da valutare in base alle prestazioni.

Decisioni del 6 dicembre 2026 per la prima realizzazione:

- la revisione comprende anche tipo dell'esercizio (risposta multipla o aperta), punteggio massimo e soluzioni delle varianti;
- il contenitore del corso è accessibile ai docenti del corso (fino al 10 dicembre 2026 soltanto al proprietario, prima che i docenti fossero introdotti);
- in questa fase si realizzano revisioni, contenitore personale e contenitore del corso; il contenitore pubblico è rinviato a una fase successiva, con il modello già predisposto;
- migrazione dei dati esistenti: ogni esercizio d'archivio diventa una revisione radice con un riferimento nel contenitore personale del proprietario. Una copia in un compito identica al suo esercizio d'archivio punta alla stessa revisione; se ne differisce diventa una revisione figlia di quella d'archivio; se l'esercizio d'archivio non esiste più diventa una radice. In ogni caso diventa un riferimento del compito nel contenitore del corso, conservando l'identificativo usato dai codici;
- il pulsante «Aggiorna» del compito diventa un avviso «disponibile una versione più recente» con la scelta della revisione da usare; «Elimina esercizio» nell'archivio toglie il riferimento: le revisioni restano, i compiti che le usano non cambiano e la storia resta consultabile da lì.

Decisioni del 10 dicembre 2026, implementate lo stesso giorno, sugli **esercizi del corso**:

- il contenitore del corso ha una propria pagina, «Esercizi del corso» (`#/corsi/{id}/esercizi`, raggiungibile dalla pagina del corso): raccoglie le proposte di esercizi da cui scegliere per i compiti, prima di decidere in quale compito o parte (risposta multipla o aperta) usarle. Gli esercizi si scrivono, cercano, modificano e tolgono come nell'archivio personale, con l'elenco delle versioni; se esistono versioni più recenti visibili, per esempio ritoccate in un compito, la pagina dell'esercizio (del corso o dell'archivio) lo segnala e propone di usare la più recente; «Usa questa versione» sceglie una qualunque versione dell'elenco senza crearne di nuove e senza cambiare i compiti (16 dicembre 2026);
- il contenitore del corso è distinto dagli esercizi dei compiti: aggiungere un esercizio del corso a un compito crea un riferimento del compito alla stessa revisione, senza copie; togliere l'esercizio dal corso non cambia i compiti. Nel compito, «Aggiungi esercizi» sceglie fra esercizi del corso (predefinito) e archivio personale, e ogni esercizio indica se è presente negli esercizi del corso o nel proprio archivio;
- «Collega…» aggiunge un esercizio a un altro contenitore a cui si accede (l'archivio personale o gli esercizi di un altro corso) senza copiarlo, come previsto per i contenitori; un esercizio, cioè un albero di revisioni, compare al più una volta per contenitore;
- il tipo dell'esercizio può cambiare in una nuova revisione (vedi «Esercizi a risposta aperta e modelli di stampa»), così una proposta può diventare un esercizio a risposta multipla o aperto restando lo stesso esercizio, con la storia delle versioni;
- il corso avrà più docenti, e tutti accederanno agli esercizi del corso con gli stessi permessi. L'accesso è definito in un solo punto, l'insieme dei corsi in cui l'utente insegna, cioè i corsi di cui è docente (vedi «Docenti del corso»). Ogni revisione registra l'autore, quindi l'elenco delle versioni mostra chi ha proposto o modificato un esercizio.

Stato al 6 dicembre 2026: sono implementati dati, backend, operazioni GraphQL e interfaccia (migrazione `0015`); il contenitore pubblico no. Il 10 dicembre si aggiungono la pagina degli esercizi del corso, il collegamento tra contenitori e il cambio di tipo, senza nuove migrazioni.

- Gli esercizi d'archivio sono riferimenti del contenitore personale, con lo stesso identificativo di prima; gli esercizi dei compiti sono riferimenti a revisioni e conservano il proprio identificativo, quindi i codici già generati restano validi. I dati esistenti sono convertiti come deciso.
- Salvare un esercizio crea una revisione figlia e sposta il riferimento, ma soltanto se il contenuto cambia; eliminarlo toglie il riferimento. Aggiungere un esercizio a un compito non copia nulla; lo stesso esercizio (lo stesso albero) compare al più una volta per compito.
- La pagina dell'esercizio d'archivio mostra le versioni visibili (antenati e discendenti, comprese quelle ricavate nei propri compiti) con anteprima e compiti che le usano.
- Nel compito ogni esercizio indica se esistono versioni più recenti visibili; «Versioni» mostra antenati e discendenti visibili della versione in uso e permette di sceglierne una dello stesso esercizio; «Ritocca» crea una revisione figlia usata soltanto dal compito. Con varianti generate entrambi ammettono soltanto versioni compatibili con le varianti con elaborati, ed eliminano, dopo un avviso, le varianti inutilizzate per cui la versione non va bene.

Questioni aperte:

- contenitori di gruppo e loro gestione;
- eventuale stato delle proposte negli esercizi del corso (per esempio approvata o scartata) e discussione tra docenti;
- utilizzo registrato per esercizio o anche per variante effettivamente stampata;
- interfaccia del contenitore pubblico.

### Lettura ottica

Decisione concordata il 1° dicembre 2026, che sostituisce la precedente («la lettura ottica resta esterna»): Gradient legge direttamente il PDF della scansione dei fogli che ha stampato. Il docente carica il PDF, l'elaborazione avviene in background con l'avanzamento visibile, e i fogli con risposte doppie o incerte vanno a una revisione manuale con il ritaglio della griglia; il lettore non decide da solo nei casi dubbi. L'importazione del CSV `codice;matricola;risposte` da lettori esterni resta prevista.

Il lettore (`gradient/omr.py`) individua i quattro segni agli angoli, corregge rotazione, spostamento e riduzione della stampa, riconosce i fogli capovolti, legge il codice dalle caselle annerite in stampa, che fanno anche da calibrazione del foglio, e classifica ogni domanda. Le coordinate delle caselle vengono dal modello di stampa.

Correzione con caselle complementari, attivabile per ogni compito con un'opzione (attiva per impostazione predefinita) e spiegata sul foglio quando è attiva: annerire tutte le caselle di una domanda tranne una indica la risposta rimasta bianca, annerirle tutte annulla la risposta. Interpretazione di ogni domanda:

- nessuna casella: risposta vuota; una casella: quella risposta;
- con l'opzione attiva, tutte tranne una (soltanto da 3 risposte in su; di norma le domande ne hanno almeno 4): la risposta rimasta bianca; tutte: risposta annullata, equivalente alla vuota;
- ogni altra combinazione è una risposta multipla e va in revisione manuale, come qualsiasi casella con annerimento intermedio.

Verificato su 10 fogli compilati a mano e scansionati (Xerox VersaLink, 200 dpi a colori): tutte le letture corrette, compresi correzioni, annullamenti e segni deboli mandati in revisione. Quei fogli avevano i segni a 5 mm dal bordo, in parte tagliati dalla stampante: per questo i segni sono stati spostati a 7 mm.

A ogni stampa («Scarica PDF») Gradient memorizza in ogni variante stampata le coordinate delle sue caselle, ricavate dalla stessa compilazione del PDF: la posizione della griglia dipende dal compito (titolo, tempo, istruzioni) e dal modello di stampa, e cambiare un'impostazione dopo la stampa la sposterebbe rispetto alla carta. La lettura usa le coordinate dell'ultima stampa di ogni variante. Con la migrazione `0026` le stampe non si conservano più a parte: una variante inutilizzata prende le coordinate di ogni nuova stampa, una variante in uso si ristampa soltanto se le coordinate restano le stesse (altrimenti la stampa è rifiutata, per proteggere i fogli già distribuiti). Il riconoscimento automatico della stampa confrontando le caselle trovate con quelle previste è stato provato e scartato: con una griglia periodica una stampa sbagliata può coincidere spostata di una riga. La scansione consigliata è a 300 dpi in scala di grigi, con il foglio intero.

È implementata la lettura dall'interfaccia (sezione «Lettura ottica» della pagina del compito):

- si carica il PDF della scansione (fino a 200 MB e 1000 pagine); l'elaborazione avviene in background, una scansione alla volta, con l'avanzamento visibile, e usa le posizioni delle caselle dell'ultima stampa di ogni variante. Ogni foglio letto alimenta l'elaborato senza dati del suo codice (vedi «Varianti ed elaborati»);
- per ogni pagina la scansione mostra codice, studente, risposte, chiave e punteggio secondo lo schema del compito; le risposte sono colorate in giuste, sbagliate e da rivedere. Lo stato è «letto», «da rivedere», «rivisto» o «illeggibile» (segni o codice non trovati); finché la scansione è in coda o in lettura i suoi fogli sono «in lettura» (deciso il 16 dicembre 2026): non sono da rivedere, perché abbinamento degli studenti e controllo dei codici ripetuti avvengono al termine della lettura. Nel frattempo tutto il compito è bloccato, perché l'abbinamento riguarda tutti i suoi elaborati: non si confermano fogli, anche di altre scansioni, non si aggiungono, modificano o eliminano elaborati, non si rendono definitive o eliminano varianti e non si registra nella tabella (errore `BUSY`). Deciso il 12 dicembre 2026, per chi usa la pagina la revisione è una sola: «da rivedere» comprende sia le risposte incerte (risposte multiple o incerte, caselle che non coincidono bene con la stampa, codice letto in più pagine) sia, nelle varianti anonime con una tabella collegata, lo studente da confermare o da scegliere, sia il foglio senza elaborato (codice già elaborato, variante inutilizzata, codice sconosciuto), con un solo filtro «Da rivedere». Nella riga aperta un testo spiega che cosa controllare (le risposte, il nome) o, se non serve, che si possono comunque correggere, e che la tabella cambia soltanto con «Registra nella tabella» nella pagina del compito; un solo pulsante «Conferma» salva insieme elaborato del foglio, risposte e studente nell'elaborato (`confirmScanSheet`, in un'unica transazione) e chiude la riga, «Chiudi» la chiude senza salvare;
- la revisione di un foglio mostra il ritaglio della griglia scansionata e l'annerimento di ogni casella, e permette di confermare o correggere le risposte (una lettera per domanda, «-» per la vuota) oppure di tornare alla lettura ottica. Il punteggio manca finché restano risposte multiple o incerte. Deciso il 16 dicembre 2026: la tabella delle domande riproduce la griglia stampata, una colonna per domanda con le caselle in verticale; per i segni incerti il campo delle risposte contiene già una risposta proposta (`suggested_answer` in `gradient/omr.py`: con caselle annerite si ignorano le incerte, altrimenti le incerte contano come annerite; nessuna proposta se restano più caselle), che diventa definitiva soltanto con «Conferma»;
- il PDF caricato non viene conservato: restano letture e ritagli, eliminati insieme alla scansione; risposte e studenti confermati restano negli elaborati. Se il server si riavvia durante l'elaborazione, la scansione risulta interrotta e il file va ricaricato.

#### Studenti delle varianti anonime

Nelle varianti anonime lo studente scrive a mano cognome, nome e matricola nell'intestazione. Deciso il 12 dicembre 2026, dopo una prova su fogli compilati a mano (script in [experiments/ocr/](experiments/ocr/README.md)):

- il riconoscimento della scrittura (modello TrOCR) è un servizio facoltativo separato, in un proprio container (`ocr/`): senza servizio configurato Gradient funziona come prima e lo studente degli elaborati anonimi si sceglie a mano;
- i candidati sono gli studenti della tabella collegata al compito, al momento del caricamento della scansione. Per ogni campo il servizio valuta quanto ciascun valore della tabella, tra i più vicini alla lettura, è compatibile con la scrittura; un campo che non corrisponde costa una penalità fissa, così una matricola scritta male o assente dalla tabella non impedisce l'abbinamento tramite cognome e nome;
- l'elaborato del foglio si abbina automaticamente allo studente migliore se lo scarto dal secondo è ampio e nessun altro foglio del compito indica lo stesso studente con una corrispondenza simile (se un foglio lo supera nettamente, resta abbinato quello); altrimenti la proposta va confermata (il foglio è «da rivedere»). Uno studente assente dalla tabella finisce quindi in revisione;
- la revisione mostra l'intestazione scansionata, la lettura e lo studente proposto; si può confermare, scegliere un altro studente della tabella o nessuno, e tornare alla proposta. Gli studenti scelti a mano non vengono proposti per altri fogli, che si riabbinano;
- i fogli delle varianti personali non passano dal riconoscimento: lo studente è quello previsto, e un foglio personale usato da un altro studente si corregge a mano nell'elaborato.

#### Registrazione nella tabella

Implementata secondo le decisioni in «Compiti a risposta multipla» e, dal 13 dicembre 2026, a partire dagli elaborati del compito: «Registra nella tabella» nella sezione «Elaborati» della pagina del compito apre l'associazione dei sette dati alle colonne della tabella del compito (nuova colonna con nome proposto, colonna esistente del tipo giusto, oppure «Non registrare») e un'anteprima ricalcolata a ogni scelta: elaborati con risposte da registrare, celle vuote da scrivere, valori diversi da quelli già presenti (vecchio → nuovo), studenti da aggiungere ed elaborati esclusi con il motivo (risposte da rivedere, studente da confermare o non scelto, stesso studente in più elaborati). Il codice della variante unica è vuoto e non si scrive. I valori diversi si sovrascrivono soltanto spuntando la conferma; altrimenti restano quelli della tabella. Gli studenti da aggiungere sono gli elaborati segnati come «Nuovo studente» nella scelta dello studente, dove cognome, nome e matricola letti si correggono accanto all'intestazione scansionata e restano salvati nell'elaborato (segnalando se la matricola è già di uno studente della tabella), e le varianti personali il cui studente non è nella tabella (cercato per riga d'origine o matricola), con cognome, nome e matricola letti o del codice, modificabili e da spuntare. La nuova colonna voto del punteggio ha come massimo il numero di domande per il punteggio più alto dello schema (negativi ammessi se lo schema li prevede); i conteggi vanno in colonne numero, senza scala. Per un elaborato anonimo abbinato a uno studente della tabella si possono indicare, guardando l'intestazione, dati anagrafici da aggiornare nella riga (deciso il 12 dicembre 2026: tipicamente una matricola mancante, ma anche un cognome o un nome sbagliato; soltanto nelle varianti anonime, dove c'è la scrittura da confrontare); restano nell'elaborato e la registrazione li elenca come vecchio → nuovo, applicandoli alle righe di quelli spuntati (tutti all'inizio); una matricola già di un altro studente della tabella è rifiutata. La registrazione è atomica e passa dall'ORM, quindi entra nello storico; il compito ricorda le colonne usate e le ripropone.

Ordine di lavoro concordato: archivio degli esercizi con testi (implementato); preparazione del compito e generazione dei codici (implementato); stampa (implementata); lettura ottica (implementata); registrazione di codice, risposte e punteggio nella tabella (implementata); varianti ed elaborati (implementati); importazione ed esportazione.

### Varianti ed elaborati

Ristrutturazione decisa e implementata il 13 dicembre 2026 (migrazione `0026`, tabelle `exam_variants` ed `exam_submissions`). Elimina l'associazione con lo studente su due livelli: prima lo studente di un foglio era fissato nel codice personale alla generazione e, per i codici anonimi, nel foglio della scansione. Le scelte di realizzazione non discusse in precedenza sono indicate in «Realizzazione».

#### Variante del compito

La **variante del compito** sostituisce il precedente codice compito ed è la composizione stampata. Per non confonderla con le varianti dei singoli esercizi, nella documentazione e nell'interfaccia si dice sempre «variante del compito» o «variante dell'esercizio». Ha:

- un **codice**: numerico da 101 come i precedenti codici compito, oppure vuoto;
- la **composizione**: ordine degli esercizi, variante di ciascun esercizio e ordine delle risposte, da cui si ricavano chiave di correzione e punteggi;
- lo **studente previsto** dei codici personali: i dati copiati e stampati sul foglio, che non cambiano;
- le **coordinate delle caselle** registrate alla stampa, per la lettura ottica, e la data dell'ultima stampa.

Il **codice vuoto** è ammesso soltanto se il compito ha un'unica variante: esercizi nell'ordine del compito, prima variante di ciascuno, risposte nell'ordine scritto. È il caso dei libretti A3 uguali per tutti, stampati senza codici. Con più varianti ogni variante ha un codice. Un elaborato senza codice non si potrebbe valutare, perché non si saprebbe quali domande sono state date.

Lo stato della variante non si memorizza: si ricava dagli elaborati.

- **inutilizzata**: nessun elaborato. Si ristampa liberamente, aggiornando le coordinate, quindi anche le prove di stampa si possono scansionare. Si elimina senza conseguenze, e il suo codice si può riassegnare in una generazione successiva. Non serve ricordare il codice più alto mai usato: nel database ci sono tutti i codici utili.
- **in uso**: almeno un elaborato. Non si elimina. Si ristampa, per esempio per un foglio rovinato, soltanto se le coordinate risultano identiche; altrimenti la stampa viene rifiutata spiegando il motivo, perché i fogli nuovi non si potrebbero leggere come quelli vecchi.

Le coordinate si registrano foglio per foglio durante la compilazione Typst. Nel modello A4 sono di fatto uguali per tutte le varianti di un compito, perché la griglia precede i testi e dipende soltanto da dati comuni (titolo, numero di domande e di risposte, cifre del codice). Restano comunque per variante, così sono giuste anche nei casi particolari. Si memorizzano nella variante, e la tabella delle stampe (`exam_prints`) non serve più. La lettura ottica usa le coordinate della variante del codice letto, e non più quelle dell'ultima stampa. Il modello A3 non ha caselle e non registra coordinate.

Fino a quando esistono varianti in uso, gli esercizi del compito non si aggiungono, tolgono o riordinano, e «Ritocca» e «Versioni» ammettono soltanto revisioni compatibili con le varianti in uso (vedi sopra). Se le varianti sono tutte inutilizzate, come durante le prove di composizione, aggiungere, togliere o riordinare esercizi le elimina, con un avviso, e le lascia rigenerare; una nuova versione di un esercizio elimina soltanto le varianti per cui non va bene, avvisando soltanto se ce ne sono.

#### Elaborato

L'**elaborato** è il compito di uno studente. Ha:

- un **riferimento alla variante**: più elaborati possono avere la stessa variante, per esempio tutti quelli di un compito a variante unica;
- lo **studente effettivo**: riga della tabella del compito, studente nuovo o da identificare, con l'origine dell'associazione (dal codice personale, dal riconoscimento della scrittura, scelto a mano);
- per ogni esercizio le **risposte** (lettere per la risposta multipla) e i **punti**, con la loro fonte (scansione o inserimento a mano).

Un elaborato **senza dati** è un foglio distribuito di cui si attende il ritorno; uno **con dati** è stato consegnato e recuperato.

L'associazione con lo studente esiste soltanto nell'elaborato. Le scansioni sono fonti: il foglio scansionato conserva ritagli, letture, riconoscimento della scrittura e candidati, e la conferma, automatica nei casi sicuri, scrive sull'elaborato. Anche la registrazione nella tabella legge dagli elaborati.

#### Varianti in bozza e definitive, creazione degli elaborati

Deciso il 14 dicembre 2026, al posto della «stampa finale» (casella che al download del PDF creava gli elaborati): per l'utente una variante con codice è **definitiva** se ha elaborati, cioè è in uso, e **in bozza** altrimenti. Le bozze sono **stampate**, se il PDF le ha già incluse almeno una volta e ne ha quindi fissato le posizioni delle caselle, oppure **da stampare**. Le posizioni si calcolano soltanto scaricando il PDF, non generando le varianti.

- Le varianti nascono in bozza da stampare. Scaricandone il PDF diventano bozze stampate; una bozza stampata riscaricata prende le posizioni nuove, anche se il compito è cambiato, perché i suoi fogli non risultano distribuiti.
- **Rendi definitive** crea un elaborato senza dati per ogni bozza stampata: nelle varianti personalizzate (con il nome dello studente stampato sul foglio) lo studente effettivo iniziale è quello previsto, nelle anonime non c'è studente. Da quel momento le varianti compaiono nell'elenco degli elaborati, le scansioni si collegano da sole e non si possono eliminare per errore. Vale anche per varianti aggiunte in seguito, per esempio per studenti iscritti dopo.
- La sezione «Varianti e stampa» mostra quante varianti sono definitive (che compaiono nell'elenco degli elaborati) e, se ce ne sono, le bozze stampate, con «Rendi definitive» ed «Elimina», e le bozze da stampare, con «Scarica il PDF delle varianti da stampare» (PDF delle sole varianti mai stampate; nessun invio alla stampante) ed «Elimina». «Scarica PDF di tutte le varianti» resta per ristampare e compare soltanto se ci sono varianti stampate o definitive (15 dicembre 2026); una variante definitiva si ristampa soltanto se le caselle restano nella stessa posizione. L'elenco delle varianti si apre su richiesta.
- Un elaborato aggiunto a mano con il codice di una variante richiede che la variante sia stampata: senza stampa non c'è un foglio da leggere, e un codice digitato male si nota subito.
- «Scarica Typst» non registra stampe: chi stampa i fogli compilando lo ZIP fuori da Gradient non ha la garanzia della lettura ottica.
- Non è previsto per ora un modo per riportare in bozza le varianti definitive: si eliminano gli elaborati senza dati.
- In un compito a **variante unica** (senza codice) le varianti non hanno bozze e non si sa quanti elaborati creare. Gli elaborati si creano a mano, da una scansione, oppure con «crea un elaborato per ogni studente della tabella», eventualmente limitato a una vista con filtro. Per esempio, nell'A3 corretto dai tutor, gli studenti che hanno consegnato il quiz.
- Il docente può sempre aggiungere elaborati a mano, con studente o senza.

#### Anomalie

- Due elaborati della stessa variante con codice sono un'anomalia, non un errore impedito dal database. Possono essere una seconda scansione dello stesso foglio o una fotocopia data a due studenti. Un foglio scansionato di una variante il cui elaborato ha già dati va in revisione, e si sceglie se è lo stesso foglio (si tiene uno dei due dati) o un altro studente (nuovo elaborato della stessa variante).
- Più elaborati della variante a codice vuoto sono normali, e si distinguono dallo studente.
- Lo stesso studente effettivo in due elaborati dello stesso compito è sempre un'anomalia da rivedere.
- Un foglio scansionato di una variante inutilizzata o di un codice inesistente va in revisione, perché probabilmente il codice è stato letto male. Se lo si conferma, si crea l'elaborato e la variante passa in uso.
- I dati già presenti in un elaborato non vengono mai sovrascritti automaticamente.

#### Eliminazione

- Gli elaborati **senza dati** si eliminano senza conseguenze, anche tutti insieme: è il caso dei fogli avanzati o degli studenti assenti, fisicamente distrutti. Le loro varianti tornano inutilizzate, quindi cancellabili e riassegnabili.
- Eliminare un elaborato **con dati** richiede un avviso esplicito sulle risposte e sui punti che si perdono.
- Le **varianti in uso** non si eliminano: prima vanno eliminati i loro elaborati.

#### Interfaccia

Nella pagina del compito:

- **elenco degli elaborati**, quello principale. Per ognuno: codice della variante, studente previsto ed effettivo, se ha dati, risposte e punti. Permette l'inserimento e la correzione a mano senza scanner:
  - lo studente effettivo;
  - le risposte della risposta multipla, trascrivendo i risultati;
  - i punti degli esercizi aperti, che ammettono i modificatori `+` e `-`, ed eventualmente `L`, secondo le regole dei voti;

  e l'aggiunta di elaborati. Uno studente iscritto che riceve un foglio diverso dal suo è una correzione a mano dello studente effettivo, perché l'assegnazione sbagliata è responsabilità del docente che ha distribuito il foglio. La scrittura sui fogli personali non viene letta, perché nella posizione attesa c'è il nome stampato, magari cancellato e riscritto.

  **Elenco unico** (deciso e implementato il 14 dicembre 2026): l'elenco degli elaborati e quello dei fogli di una scansione sono la stessa funzionalità. Le righe sono gli elaborati, con il foglio che li alimenta se c'è, e i fogli scansionati senza elaborato (illeggibili, da collegare, scartati). Filtri: tutti (esclusi gli scartati), da rivedere, illeggibili, senza dati, scartati. Colonne: codice, studente con l'origine, matricola, risposte colorate rispetto alla chiave, chiave, punteggio, punti degli esercizi aperti, fonte (pagina della scansione o inserimento a mano) e stato. Un clic apre la riga in una finestra con le frecce per passare alle altre righe del filtro: per un foglio la scansione con la revisione di risposte, studente e collegamento, per un elaborato senza foglio l'inserimento a mano. La pagina della scansione mostra lo stesso elenco limitato alle righe dei suoi fogli, ordinate per pagina, soltanto per la revisione: aggiunta, eliminazione, «Uno per ogni studente della tabella» e «Registra nella tabella» restano nella pagina del compito;
- **varianti**: si mostra quante sono definitive e quante in bozza, stampate o da stampare, con generazione, stampa, «Rendi definitive» ed eliminazione delle bozze (vedi «Varianti in bozza e definitive»). L'elenco delle varianti si apre soltanto su richiesta esplicita. Le varianti definitive compaiono attraverso i loro elaborati.

**Foglio dell'elaborato** (deciso e implementato il 18 dicembre 2026): nell'elenco il codice di ogni elaborato, e nella finestra dell'elaborato il pulsante «Foglio (PDF)», apre in una nuova scheda il foglio della sua variante, con lo stesso impaginato della stampa. Con il modello A4 il foglio riporta lo studente effettivo (dalla tabella, i dati corretti dello studente nuovo o quello previsto dalla variante personalizzata), il punteggio con esatte, sbagliate, vuote e da rivedere al posto delle istruzioni, e le risposte date: piene in verde se giuste e in rosso se sbagliate, la giusta non data cerchiata in verde, lo stato di ogni domanda (✓, ✗, –, ?) sotto la griglia e accanto al numero dell'esercizio, perché il colore non basti da solo. Il PDF è per lo schermo, quindi fa eccezione alla regola delle scritte nere. Si mostrano le risposte confermate dell'elaborato (quelle interpretate, non i segni tracciati, visibili nella scansione); senza risposte il foglio è il testo della variante. Testo e chiave sono quelli della revisione in uso, come il punteggio dell'elenco: dopo un ritocco non è il testo stampato, che non è conservato. Con il modello A3 il foglio sono le pagine A4 in ordine, senza i punti. Il foglio non registra stampe e non è accessibile agli studenti; mostrarlo agli studenti per la visione del compito è una proposta aperta.

Il CSV degli elaborati sarà definito in seguito.

#### Migrazione

- Ogni codice compito esistente diventa una variante, con composizione, studente previsto e coordinate dell'ultima stampa.
- Per ogni codice **già stampato** si crea un elaborato, come se fosse stato reso definitivo. I codici mai stampati restano varianti inutilizzate.
- Per ogni foglio delle scansioni già acquisite, risposte confermate e studente vanno nell'elaborato del suo codice; se manca, se ne crea uno.
- Se più fogli hanno lo stesso codice prevale il più recente (scansione più recente, poi pagina successiva); gli altri restano da rivedere, senza elaborato, con un avviso. Verificato il 13 dicembre 2026 su una copia del database di produzione: nessun codice era stato letto in più fogli; i codici stampati sono diventati varianti con elaborato e i fogli scansionati hanno alimentato i loro elaborati, con le stesse risposte e gli stessi studenti, e l'anteprima della registrazione coincide con i valori già registrati nella tabella, salvo gli studenti nuovi non ancora aggiunti.
- I compiti A3 senza codici non avevano dati da convertire: diventano compiti a variante unica alla prima stampa, che crea la variante senza codice.

#### Realizzazione

Scelte fatte nell'implementazione del 13 dicembre 2026, da confermare con l'uso:

- un foglio scansionato si collega da solo all'elaborato senza dati del suo codice non ancora alimentato da un altro foglio. Altrimenti resta «da rivedere» senza elaborato e la revisione propone: è lo stesso foglio di un elaborato del codice (la nuova lettura sostituisce i dati e i fogli che lo alimentavano diventano **scartati**), è un nuovo elaborato della stessa variante (fotocopia, oppure variante inutilizzata distribuita senza stampa finale), oppure scarta il foglio. Il foglio di un codice sconosciuto si può soltanto scartare;
- l'elaborato ha le risposte della risposta multipla in un'unica stringa e i punti per esercizio aperto; la fonte è il foglio scansionato collegato, se c'è, altrimenti l'inserimento a mano. I punti ammettono `+`, `-` e `L` ed entro il punteggio massimo dell'esercizio, se indicato; per ora non si registrano nella tabella;
- «Uno per ogni studente della tabella» crea gli elaborati della variante unica per tutti gli studenti della tabella che non ne hanno uno, senza filtro della vista; con varianti con codice non è disponibile;
- lo stesso studente in due elaborati non si può scegliere a mano (è rifiutato se l'altro elaborato lo ha scelto a mano); negli altri casi i due elaborati sono esclusi dalla registrazione nella tabella con il motivo, ma l'elenco degli elaborati non li evidenzia ancora;
- eliminare un elaborato con dati chiede conferma elencando le conseguenze: risposte e punti persi, fogli scansionati collegati da ricollegare, variante che può tornare inutilizzata, valori già registrati nella tabella che restano.

#### Prospettive e questioni aperte

In prospettiva, non ora: scansione degli elaborati di un compito a variante unica, che si distinguono soltanto dal nome scritto sul foglio; scansione degli esercizi a risposta aperta, con una valutazione proposta da un sistema di AI e confermata dai docenti. La struttura per esercizio dell'elaborato deve poterli accogliere.

Questioni aperte:

- formato del CSV degli elaborati;
- evidenza delle anomalie (stesso studente in più elaborati, più elaborati della stessa variante con codice) nell'elenco degli elaborati, per esempio con un filtro;
- creazione degli elaborati della variante unica limitata a una vista con filtro;
- proposta: estendere la registrazione nella tabella ai punti dei singoli esercizi aperti, in colonne voto (oggi i punteggi dei singoli esercizi non si registrano).

#### Correzione affidata ai tutor

I compiti A3 a risposta aperta vengono corretti da tutor che non sono docenti del corso. Dal 15 dicembre 2026 i tutor possono accedere alla tabella tramite una condivisione («Condivisione delle tabelle»). Prima non accedevano a Gradient: ricevevano un CSV con cognome, nome e matricola degli studenti, per esempio quelli che hanno consegnato il quiz già scansionato, cioè con sì in una colonna flag della tabella. Lo restituivano con i punti degli esercizi, e il docente lo caricava. Il CSV restituito può contenere righe di studenti che nella tabella non ci sono, mai visti prima o non iscritti.

Come primo passo il flusso si appoggia alle tabelle, non agli elaborati:

- esportazione in CSV di una vista della tabella: righe del filtro, colonne visibili. Implementata il 14 dicembre 2026 con il pulsante **Esporta CSV…** della pagina della tabella, che apre una finestra di opzioni; il file si genera nel browser dai dati mostrati. Si esportano le colonne visibili nell'ordine della vista, con intestazioni uguali ai nomi delle colonne (`|` compreso), e le righe che la griglia mostra nell'ordine della vista, comprese quelle modificate e non ancora escluse da «Riapplica»; se ci sono righe selezionate si può scegliere di esportare soltanto quelle (scelta proposta). Opzioni: separatore di colonna (virgola, predefinito, punto e virgola o tabulazione); separatore decimale di voti e numeri (punto, predefinito, o virgola); voti con modificatore come nella griglia (`27+`, `30L`, predefinito), come numero (`+` e `-` valgono 1/3, la lode 0, arrotondato a due decimali) o in due colonne, voto e «modificatore». Le colonne calcolate escono con i due decimali mostrati, flag `sì`/`no`, DSA e DIS `sì` o vuoti, vuoto per il mancante. File UTF-8 con BOM e righe CRLF; le opzioni si ricordano nel browser. Con le opzioni predefinite il file si ricarica in Gradient con lo stesso riconoscimento delle intestazioni;
- caricamento di un CSV in una tabella esistente anche su colonne personalizzate, esistenti o nuove. Ogni valore viene letto secondo il tipo e la configurazione della colonna di destinazione: per i voti i modificatori che la colonna ammette.

I dettagli sono da concordare. Il 15 dicembre 2026 è stata decisa e implementata la condivisione di una tabella, limitata alle colonne scelte dai docenti («Condivisione delle tabelle»), che rende superfluo il passaggio del CSV per la correzione.

### Esportazione in PDF e copia della vista

Richieste e implementate il 22 dicembre 2026, nel menu «Tabella ▾», anche per chi riceve una condivisione. Come per il CSV riguardano le colonne visibili nell'ordine della vista e le righe mostrate, oppure soltanto le selezionate. I valori sono quelli del CSV, con i voti come nella griglia (`27+`) e gli stati con la parola intera; il separatore decimale è il punto o la virgola. L'allineamento delle colonne è quello della griglia. Le opzioni si ricordano nel browser. I dettagli che seguono sono scelte proposte.

- **Esporta PDF…**: fogli A4 con corso, titolo (il nome della tabella, modificabile), data, luogo e numero di studenti, poi la griglia con l'intestazione a più livelli ripetuta su ogni pagina. L'orientamento è automatico, verticale o orizzontale; il testo si rimpicciolisce da 10 fino a 6 punti perché la tabella stia nella larghezza, poi le celle vanno a capo. I colori dei voti sono quelli della vista e si possono togliere. Il file ha lo stesso nome del CSV.
- **Copia…**: negli appunti, in uno di tre formati. «Tabella» è una tabella formattata, con i colori facoltativi, per email, Word e fogli di calcolo; i programmi che accettano soltanto testo ricevono le colonne separate da tabulazioni. «Testo allineato» usa colonne allineate da spazi fra tre apici inversi, che WhatsApp, Telegram e Slack mostrano a spaziatura fissa. «Markdown» è una tabella Markdown. Nel testo allineato e in Markdown l'intestazione è su una riga sola (`Esercizi|1` diventa «Esercizi 1»).

### Altre proposte sulle colonne

Le colonne calcolate sono descritte in «Colonne calcolate». Proposta in discussione, non ancora approvata né implementata: l'aggiunta di più colonne di esercizi in un'unica operazione e la copia della struttura delle colonne da un'altra tabella.

Questioni aperte:

- se la lode debba essere ammessa soltanto sul massimo della scala.

## Riepilogo del corso

Ogni corso deve avere una tabella riassuntiva non associata a una prova. Le sue colonne sono configurabili: il docente può scegliere quali risultati delle prove includere, in quale ordine, e aggiungere colonne personalizzate e calcolate, per esempio la media di tre compitini. Non è obbligatoria una colonna per ogni prova. È prevista la possibilità di aggiungere rapidamente colonne collegate ai risultati delle prove; i dettagli dell'interazione restano da definire.

I risultati delle prove devono alimentare il riepilogo senza richiedere di reinserire i voti. Il criterio con cui una prova espone il proprio risultato al riepilogo è ancora da definire.

Le colonne collegate ad altre tabelle tramite matricola sono colonne calcolate la cui formula usa colonne di altre prove (29 dicembre 2026, vedi «Colonne di altre prove» in «Colonne calcolate»), già disponibili in ogni prova. Rimuovere una colonna collegata dal riepilogo non elimina la prova di origine.

Il riepilogo è anche l'elenco degli studenti del corso. Decisioni concordate:

- le righe sono automatiche: compare ogni matricola presente in almeno una tabella del corso. Aggiungere uno studente a una prova lo aggiunge al riepilogo. Le righe senza matricola non possono essere collegate e vengono mostrate a parte come «da identificare»;
- nome e cognome nel riepilogo sono presi dalla prova più recente in cui compare la matricola e non si modificano nel riepilogo: si correggono nella prova. Questo non sincronizza i dati tra le tabelle delle prove.

La prova più recente si stabilisce con la data della tabella; per le tabelle senza data si usa la data di creazione. Restano da definire il trattamento dell'email e l'eventuale aggiunta manuale di righe al riepilogo.

Orientamento del 25 dicembre 2026, da confermare: il riepilogo sarà probabilmente prodotto in automatico, sintetizzando tutti i dati del corso. Resta da stabilire quanto sia ancora configurabile dal docente.

### Flag DSA e DIS

DSA e DIS sono due flag indipendenti nelle tabelle delle singole prove, provenienti dalle iscrizioni. Sono on/off: una cella vuota rappresenta off, non uno stato sconosciuto.

Il riepilogo può includere colonne facoltative che aggregano separatamente questi flag con un OR: il risultato è on se almeno una prova del corso ha il flag attivo per quella matricola. Si considerano le prove della specifica edizione del corso, anche quando le loro colonne voto non sono presenti nel riepilogo. Non si trasferiscono i flag automaticamente agli anni successivi e non si memorizza un ulteriore flag anagrafico globale. L'aggregazione riflette i dati correnti delle prove.

## Il tipo di dato voto

Un voto inserito è composto da:

- un valore numerico base decimale esatto, che può essere mancante;
- una stringa modificatore, vuota quando non è presente.

Questa è una rappresentazione logica: il formato fisico di memorizzazione in MariaDB resta da definire.

| Inserimento | Valore base | Modificatore |
| --- | --- | --- |
| `7` | 7 | vuoto |
| `7,5` | 7.5 | vuoto |
| `7+` | 7 | `+` |
| `8-` | 8 | `-` |
| `30L` o `30 e lode` | 30 | `L` |
| `22R` (rifiutato) | 22 | `R` |
| `17,5C` (congelato) | 17.5 | `C` |
| cella vuota | mancante | vuoto |

### Modificatori

L'inserimento ammette un solo modificatore tra `+`, `-`, `L` e, dal 29 dicembre 2026, `R` e `C`; ogni colonna sceglie quali ammettere. Il campo deve rimanere una stringa capace di rappresentare estensioni future, come `++`, senza cambiare la struttura del voto. Queste estensioni non sono ancora abilitate né definite. Combinazioni come `30L+` non sono previste.

Il significato numerico dei modificatori è configurabile per colonna:

- `+` aggiunge un incremento, inizialmente un terzo di punto;
- `-` sottrae un incremento, inizialmente un terzo di punto;
- `L` indica la lode e aggiunge un bonus configurabile, anche zero. Per esempio, `30L` può contribuire ai calcoli come 30, 31 o 33.

Implementato il 12 dicembre 2026 con valori fissi per tutte le colonne: un terzo di punto per `+` e `-`, bonus zero per la lode. La configurazione per colonna non è ancora disponibile.

Deciso e implementato il 29 dicembre 2026: `R` (rifiutato) e `C` (congelato) seguono un voto che si conserva ma non conta. La cella mostra `22R`, ma nei calcoli e nei filtri vale come vuota («È vuoto» dà sì), a differenza di `+`, `-` e `L`; «Testo» dà `22R`. Possono seguire anche un voto decimale (`17,5C`). Non hanno colore; nell'ordinamento stanno con gli altri voti, secondo il valore base e a parità prima; nei grafici sono fra le righe senza valore, contate a parte; nel CSV escono come `22R`, vuoti con i voti come numero, e in due colonne con voto e modificatore separati. Si distinguono dagli stati, che stanno al posto del voto: in una colonna che ammette entrambi, `R` da solo è lo stato e `22R` il voto rifiutato. Una lode rifiutata (`30LR`) non si può scrivere, perché il modificatore è uno solo. Non si usano nei punti degli esercizi degli elaborati.

La lode deve essere conservata indipendentemente dal suo bonus numerico. Anche gli altri modificatori restano distinti dal valore base: `7+` non viene sostituito in memoria con la sola approssimazione numerica del risultato.

L'inserimento di `+`, `-` o `L` su una base decimale, come `7,5+`, deve essere rifiutato. Il codice di valutazione deve comunque saper interpretare una simile combinazione qualora venga ricevuta: nell'esempio, come `7.5 + 1/3`.

### Scala e limiti

La scala appartiene alla configurazione della colonna. Deve poter indicare:

- il massimo di riferimento per i riscalamenti, per esempio 5, 10 o 30;
- se consentire valori sopra il massimo;
- se consentire valori negativi;
- una soglia di sufficienza, utilizzabile anche per la visualizzazione a colori; tipicamente 6 su 10.

Sono ammessi voti decimali. I dettagli della configurazione delle scale possono essere affinati in seguito.

### Valori mancanti

Un voto mancante è sempre distinto da uno zero. Non codifica il motivo della mancanza: assenza, ritiro, presenza e consegna possono essere descritti in altre colonne.

Deve essere possibile configurare una colonna affinché un voto mancante venga trattato come zero nei calcoli, senza trasformare il dato memorizzato in zero.

Per le formule si prevedevano tre possibili comportamenti: il vuoto conta come zero, viene escluso dal conteggio, oppure rende mancante il risultato. Deciso il 12 dicembre 2026, per ora vale soltanto l'ultimo: un valore vuoto rende vuoto il risultato di qualunque funzione che lo riceve, comprese somma e media; per contare zero si inserisce esplicitamente 0 nella cella. Gli altri comportamenti potranno essere aggiunti in seguito.

## Colonne calcolate

Implementate secondo le decisioni del 12 dicembre 2026.

Una colonna voto, numero, flag, testo o codice può essere **calcolata** (testo e codice dal 18 dicembre 2026): la scelta si fa soltanto alla creazione della colonna, che poi resta calcolata, salvo convertirla in un altro gruppo di tipi, che ne fissa i valori. Una colonna flag calcolata ha una formula sì/no, per esempio «Insufficiente» = `Voto < 18`; una colonna testo o codice calcolata una formula testo, per esempio `CONCATENA(Cognome; « »; Nome)` o `SE(Voto ≥ 18; «superato»; «da ripetere»)`; il testo vuoto vi è una cella vuota. Le sue celle sono in sola lettura nella griglia; il risultato si modifica cambiando la formula o i dati da cui dipende. Un voto calcolato ha massimo e sufficienza facoltativi, che servono ai colori, ma non modificatori né stati propri: dà un numero, un valore mancante oppure, dal 29 dicembre 2026, un voto copiato intero (vedi «Voti copiati o scelti»). Un risultato sopra il massimo o negativo si mostra comunque.

**Formula come albero.** La formula non si scrive come testo: è un albero di valutazione costruito scegliendo, in ogni casella, una colonna, un valore (numero, sì/no, testo) o una funzione. Così non si possono inserire formule sintatticamente non valide e non serve una documentazione della sintassi: ogni funzione ha nell'elenco una riga di spiegazione. L'editor mostra l'albero rientrato, un elemento per riga con gli argomenti sotto; il menu ⋮ di ogni elemento permette di applicarvi una funzione (che lo racchiude come primo argomento), di cambiare funzione conservando gli argomenti, di togliere la funzione lasciando il primo argomento e di svuotarlo. Sotto l'albero compaiono la formula in forma leggibile, per esempio `ARROTONDA(Es1 + Es2 − Bonus; 0)`, e i risultati sulle prime righe della tabella calcolati dal server; per una formula sì/no anche in quante righe della tabella dà sì. Si salva soltanto una formula completa.

**Tipi** (decisione del 12 dicembre 2026). Ogni elemento produce un numero, un sì/no o un testo. Le colonne voto e numero danno numeri, le colonne flag, DSA e DIS sì/no, le colonne testo, codice, matricola, cognome, nome ed email testi. Il catalogo dichiara il tipo di ogni argomento e del risultato: ogni casella offre soltanto colonne, valori e funzioni del tipo richiesto, e il server ricontrolla i tipi al salvataggio. Una colonna voto o numero calcolata ha una formula numerica, una colonna flag calcolata o un filtro una formula sì/no, una colonna testo o codice calcolata una formula testo.

**Funzioni.** Somma, Prodotto, Media, Minimo e Massimo con due o più argomenti; Opposto e Reciproco con uno (sottrazione e divisione si ottengono sommando l'opposto e moltiplicando per il reciproco, e così si leggono nel testo della formula); Arrotonda (valore; decimali), con i decimali un numero intero da 0 a 6 e l'arrotondamento scolastico, da ,5 in su verso l'alto e lontano dallo zero per i negativi; Riscala (valore; da massimo; a massimo), cioè valore × a massimo / da massimo. Danno un sì/no i confronti fra numeri (=, ≠, <, ≤, >, ≥), Testo uguale e Contiene fra testi (senza distinguere maiuscole e minuscole né gli spazi ai bordi), E e O con due o più condizioni, Non con una, ed È vuoto, con un argomento di qualunque tipo. Se (condizione; allora; altrimenti) dà il secondo o il terzo valore, che devono avere lo stesso tipo, numero, sì/no o testo, quello richiesto dalla casella. Primo non vuoto (29 dicembre 2026), con due o più valori dello stesso tipo, dà il primo che non è vuoto, nell'ordine indicato. Danno un testo (18 dicembre 2026) Testo (valore), con un argomento di qualunque tipo, e Concatena, con due o più valori di qualunque tipo, convertiti come in Testo e uniti senza aggiunte. La conversione in testo prende una colonna come appare nella tabella, ma con il punto decimale: `28+`, `30L`, `27.5`, la parola di uno stato (che nei calcoli vale vuoto), `sì`/`no`; un numero calcolato con il punto e al massimo quattro decimali (per meno decimali si arrotonda prima con Arrotonda). Il separatore di Concatena si sceglie nell'editor da un elenco (nessuno, spazio, virgola, punto e virgola, trattino, barra): l'editor mostra soltanto i valori, ma nella formula il separatore è un testo fra un valore e l'altro, `CONCATENA(a; « »; b; « »; c)`. I testi nelle formule conservano gli spazi e non possono essere vuoti.

**Valori.** Le formule usano le colonne della stessa riga, comprese altre colonne calcolate, senza cicli. Un voto vale il suo valore base più il valore del modificatore; rifiutato o congelato vale vuoto (vedi «Modificatori»). DSA e DIS vuoti valgono no, come sempre; un flag vuoto resta vuoto. Un valore vuoto rende vuoto il risultato di ogni funzione, anche dei confronti e di E e O (deciso il 12 dicembre 2026: `vuoto O sì` è vuoto); le sole eccezioni sono È vuoto, che non dà mai vuoto, Testo, che di un vuoto fa il testo vuoto, Se, che valuta soltanto il ramo scelto, e Primo non vuoto, così i vuoti si gestiscono esplicitamente, per esempio `SE(È VUOTO(Voto); sì; Voto < 18)`. Anche la divisione per zero (reciproco di zero, riscalamento da un massimo zero) dà un risultato vuoto. Anche Concatena dà vuoto se un valore è vuoto, così ci si accorge di un dato mancante; per ignorarlo si applica Testo al valore: `CONCATENA(TESTO(Nome); « »; Cognome)`. In futuro si potrà aggiungere un valore «errore» distinto dal vuoto, che si propaghi allo stesso modo ma si mostri diversamente, per non confondere un dato mancante con un'operazione impossibile. Il calcolo usa frazioni esatte: `7+` vale esattamente 22/3 e un terzo per tre fa esattamente uno. Il valore si mostra con al massimo due decimali, soltanto nella visualizzazione: ordinamento, colori e calcoli successivi usano il valore esatto. Gli arrotondamenti veri si chiedono esplicitamente con Arrotonda.

**Voti copiati o scelti** (deciso e implementato il 29 dicembre 2026, al posto della regola per cui un voto calcolato è sempre un numero senza modificatori). Dove la formula calcola (somma, media, confronti) un voto diventa il suo numero, come prima. Dove lo copia o lo sceglie soltanto, cioè una colonna da sola, Se e Primo non vuoto, il voto resta intero: `30L`, `7+`, `22R`, o la parola di uno stato. Un voto rifiutato o congelato e gli stati continuano a valere come vuoti: È vuoto dà sì e Primo non vuoto li salta. La colonna calcolata riporta i modificatori e gli stati delle colonne da cui copia, che servono a mostrarli ed esportarli; una colonna numero dà sempre il numero.

**Colonne di altre prove** (deciso e implementato il 29 dicembre 2026, senza migrazione). Una formula, o il filtro di una vista, può usare anche una colonna di un'altra prova dello stesso corso: vale quella della riga con la **stessa matricola**, ed è vuota se la riga non c'è o se manca la matricola. Una colonna copiata da un'altra prova non è quindi un tipo a parte, ma una colonna calcolata la cui formula è quella sola colonna. Esempi, nella tabella di un orale: `Scritto 2 › Voto`; `PRIMO NON VUOTO(Orale 3 › Voto; Orale 2 › Voto)`; `MEDIA(Parziale 1 › Voto; Parziale 2 › Voto; Parziale 3 › Voto)`.

- L'editor elenca le altre prove con le loro colonne, scritte «Prova › Colonna». Sono ammesse anche colonne calcolate, ma non cicli, nemmeno attraverso più prove.
- Una colonna usata in un'altra prova non si elimina, né si converte in un tipo che la formula non accetta, e non si elimina la prova che la contiene: il messaggio indica le colonne che la usano. Il filtro di una vista invece non blocca nulla e, se non vale più, si ignora.
- Righe e celle restano distinte: si leggono valori, non si copiano dati né si aggiungono studenti. Cognome e nome non si sincronizzano.
- I docenti vedono le formule per intero. Chi riceve una condivisione vede soltanto il valore delle colonne calcolate condivise, senza formula, e non può usare colonne di altre prove nei filtri. Condividere una colonna calcolata significa quindi condividere anche ciò che riporta da un'altra prova: è una scelta del docente.

**Orali** (deciso il 29 dicembre 2026): si tiene una prova per l'orale di ogni appello, non una per ogni giorno. Il giorno in cui ciascuno studente sostiene l'orale è una colonna data di quella tabella.

**Prenotazione degli orali** (possibile sviluppo, indicato il 29 dicembre 2026; non implementato). Con una prova per ogni appello orale si potrebbe aggiungere un sistema di prenotazione: i docenti predispongono degli slot e ogni studente sceglie il proprio. Restano da definire, fra l'altro: la forma degli slot (giorno, orario, luogo, docente, numero di posti); chi può prenotarsi e come si riconosce lo studente, che oggi non ha un accesso proprio (il collegamento fra login e matricola serve anche per i risultati personali del portale); scadenze, modifiche e disdette; se lo slot scelto compila la colonna con il giorno dell'orale, tenendo conto che il tipo data non ha l'orario.

Questioni aperte sull'uso, da concordare: se calcolare la media dei parziali nella tabella dell'orale che la usa (proposta); come trattare la regola per cui uno scritto consegnato annulla il precedente anche se insufficiente, che Primo non vuoto da solo non esprime; se ammettere colonne data calcolate, per copiare una data da un'altra prova. L'aggiunta automatica delle righe resta parte del «Riepilogo del corso», non ancora implementato.

**Calcolo sul server, senza memorizzare i risultati.** Il server calcola i valori a ogni lettura e li invia come celle ordinarie, anche dopo la modifica di una cella; il client non conosce le formule e i client API ricevono gli stessi valori. I risultati non si memorizzano, così non possono mai essere vecchi rispetto ai dati e lo storico non si riempie di valori derivati: conserva gli ingressi e le versioni della formula. Il limite è che un calcolato non è un valore fermo: se cambiano la formula o i dati, cambia anche il risultato già comunicato. Per fissare un voto finale si prevede in futuro un'azione esplicita «Copia i valori in una colonna», che scriva i risultati correnti in una colonna ordinaria, con la stessa regola della registrazione della scansione (celle vuote scritte, diverse soltanto dopo conferma).

**Memorizzazione.** L'albero sta nella configurazione della colonna, insieme all'eventuale scala, con i riferimenti alle colonne per identificativo: rinominare una colonna non cambia le formule. Le dipendenze si ricavano dalle formule quando servono, senza una tabella separata. Una colonna usata in una formula non si può eliminare, mentre una colonna usata soltanto nel filtro di una vista sì: il filtro, non più valido, si ignora e la vista mostra tutte le righe. Il cambio fra voto e numero resta possibile, anche per le colonne calcolate, che conservano la formula. Le colonne calcolate non sono destinazioni della registrazione della scansione né di «Imposta valore…».

Un voto calcolato non richiede conferma manuale. Per modificarne il risultato, il docente può aggiungere una colonna, per esempio un bonus, e includerla nella formula. Non è previsto un meccanismo di sovrascrittura manuale della cella calcolata. Le medie su tutta la colonna verranno con il riepilogo del corso.

## Aggiornamenti in tempo reale

Deciso il 16 dicembre 2026: le pagine aperte mostrano senza ricaricare le modifiche fatte da altri, per esempio i voti inseriti da un tutor in una tabella condivisa mentre il docente la guarda, o gli elaborati corretti da un collega. Riguarda la griglia di una tabella (celle, righe, colonne e permessi delle condivisioni) e le pagine del compito e della scansione (elaborati, varianti, fogli, avanzamento della lettura, che sostituisce il ricaricamento periodico).

- Una modifica avvisa anche le tabelle dello stesso corso le cui colonne calcolate ne dipendono, direttamente o attraverso altre prove (29 dicembre 2026).
- La griglia rilegge colonne e righe; ordine delle righe e filtro della vista non cambiano finché non si riapplicano, come per le proprie modifiche, quindi le righe aggiunte da altri compaiono in fondo e, con un filtro attivo, soltanto dopo «Riapplica». Le colonne nuove compaiono in fondo alla vista.
- Il valore che si sta scrivendo in una cella non viene toccato; la rilettura attende che le proprie modifiche siano salvate.
- Le modifiche contemporanee alla stessa cella non sono segnalate: vale l'ultima salvata. Se segnalarle è una questione aperta.
- Una scheda del browser nascosta non riceve aggiornamenti e rilegge tutto quando torna visibile.

Scelte tecniche concordate: Server-Sent Events invece di WebSocket, distributore degli avvisi in memoria senza Redis (basta con un solo processo del server), avvisi senza dati («la tabella è cambiata») seguiti da una nuova lettura GraphQL con i soliti controlli di accesso. Dettagli in DEVELOPMENT.md.

## Perimetro iniziale e questioni aperte

La gestione dei tentativi ripetuti non rientra nella prima fase. Quando sarà affrontata, il riferimento abituale indicato è l'ultimo tentativo, ma la regola non è ancora progettata.

Restano da discutere in particolare:

- librerie ulteriori, modalità di distribuzione e schema del database MariaDB;
- ruoli ulteriori dei docenti; scollegamento delle identità di accesso e unione di account già esistenti;
- eventuale accesso degli studenti;
- eventuali altre politiche di reimportazione, per esempio la scelta di non aggiornare l'anagrafica o la rimozione degli studenti assenti dal CSV;
- configurazione delle colonne e delle informazioni delle prove;
- ulteriori comportamenti dei valori mancanti nelle formule, valore «errore» distinto dal vuoto, configurazione per colonna dei modificatori;
- correzione delle risposte multiple e varianti dei compiti;
- comportamento dettagliato della griglia e modalità di salvataggio, compresa la segnalazione delle modifiche contemporanee alla stessa cella;
- aggiornamenti in tempo reale di altre pagine (corsi, esercizi, viste) e, con più processi del server, un canale comune per gli avvisi (per esempio Redis).
