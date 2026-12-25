# Note tecniche per lo sviluppo

Dettagli tecnici del progetto. L'avvio rapido è nel [README](README.md), la descrizione funzionale in [DOCUMENTATION.md](DOCUMENTATION.md), le istruzioni per gli agenti in [AGENTS.md](AGENTS.md).

## Scelte tecniche

Le scelte concordate sono:

- **MariaDB** per il database;
- **Python 3.14** per il backend;
- **FastAPI con Uvicorn** per il server HTTP;
- **SQLAlchemy** per i modelli e l'accesso al database;
- **Alembic** per le migrazioni dello schema;
- **GraphQL con Strawberry** per l'API;
- **React con Vite** e TypeScript per il frontend;
- **Authlib** e **HTTPX** per il login OAuth, con **itsdangerous** per lo stato OAuth;
- **pypdfium2**, **numpy** e **Pillow** per la lettura ottica delle scansioni;
- **segno** per il codice QR del link delle risposte.

Gli strumenti di sviluppo sono **uv** per dipendenze e ambiente Python, **npm** per il frontend, un **Makefile** per i comandi comuni e **Docker** per l'immagine di deploy.

GraphQL è stato scelto in particolare per il contratto client/server esplicito; Strawberry è già stato utilizzato dal committente in un altro progetto. SQLAlchemy e Alembic hanno ruoli complementari: definizione e utilizzo dei modelli il primo, evoluzione versionata dello schema il secondo.

Le altre librerie e le modalità di distribuzione sono ancora da confermare. È previsto un utilizzo ridotto, con pochissimi utenti; il contenimento del consumo di RAM sul server non è più un obiettivo progettuale (decisione del 7 dicembre 2026).

## Struttura del repository

- `gradient/`: modelli e backend; il pool del backend ha un massimo di due connessioni per processo e usa il driver asincrono `asyncmy`.
- `migrations/`: migrazioni Alembic.
- `frontend/`: applicazione React/Vite, con il proprio lockfile npm.
- `schema.graphql`: contratto GraphQL esportato.
- `tests/`: test con e senza database.
- `examples/`: CSV di esempio con dati fittizi.
- `ocr/`: servizio facoltativo di riconoscimento della scrittura a mano (FastAPI, PyTorch CPU, TrOCR), con il proprio progetto uv, lockfile e Dockerfile; non è nell'immagine principale.
- `experiments/`: esperimenti non integrati nel codice in esecuzione, ciascuno con il proprio progetto uv e un README; esclusi dall'immagine Docker. `experiments/ocr/` contiene gli script di prova di TrOCR da cui deriva il servizio `ocr/`, utili per valutarne modifiche.

Le dipendenze Python sono in `pyproject.toml` e `uv.lock`. Gli ambienti locali, `node_modules`, i risultati delle compilazioni e i file `.env` sono esclusi dal versionamento; i lockfile vanno invece conservati in Git.

Non è necessario attivare manualmente `.venv`: i comandi Python del progetto si eseguono tramite `uv run`. Il Makefile consente di sovrascrivere `UV`, `NPM`, `DOCKER` e `IMAGE`.

Le date si mostrano e si stampano nel formato giorno.mese.anno senza zeri iniziali (20.1.2027), mai gg/mm/aaaa: nel backend con `format_date` di `gradient/cells.py`, nel frontend con `formatDate` e `formatDateTime` di `frontend/src/common.tsx` (data e poi ora hh:mm). I campi di inserimento delle date restano quelli nativi del browser.

## Configurazione

Il backend e Alembic leggono `.env` dalla radice del repository tramite pydantic-settings; le variabili d'ambiente hanno precedenza. I parametri sono descritti in [.env.example](.env.example). Riavviare il backend dopo modifiche a `.env` o alle dipendenze.

Le migrazioni vengono eseguite esplicitamente (`make migrate`); il backend non le applica nel proprio lifespan.

### MariaDB di sviluppo

Il backend si collega a una MariaDB esterna, anche gestita tramite un Compose condiviso con altri progetti. I comandi Make non avviano container. Per usare un'istanza esistente, creare un database e un utente dedicati a Gradient e configurare in `.env` host, porta, nome del database e credenziali. Il backend non richiede la password root.

[compose.example.yaml](compose.example.yaml) è un esempio facoltativo con MariaDB 11.8, database e utente applicativo dedicati, volume persistente e controllo di disponibilità. Le password del file di esempio sono soltanto per lo sviluppo locale. Il database è pubblicato su `127.0.0.1:3306`; se la porta è occupata, cambiare `DB_PORT` in `.env`. `DB_HOST` descrive l'indirizzo raggiunto dal backend e non cambia il binding del container, che resta limitato a localhost.

Il servizio e il relativo volume possono essere copiati nel proprio Compose condiviso. I valori `MARIADB_*` creano database e utenti soltanto quando il volume è inizialmente vuoto: modificare `.env` in seguito non cambia automaticamente credenziali o database esistenti. Il file non rappresenta la configurazione di deploy e non avvia backend o frontend. Per fermarlo conservando il volume con i dati:

```bash
docker compose -p gradient-dev -f compose.example.yaml down
```

## Autenticazione

Il login usa authorization code, state e PKCE S256 tramite Authlib. Il backend scambia il codice con autenticazione del client HTTP Basic e legge l'identità esclusivamente dall'endpoint HTTPS userinfo, senza utilizzare ID token non verificati. Lo stato temporaneo OAuth è firmato con `AUTH_SECRET` e scade dopo dieci minuti. I token OAuth non vengono conservati.

Per Google è richiesta un'email verificata. Per UniPi il profilo è letto dall'endpoint autenticato dell'ateneo, con compatibilità per i campi WSO2 storici, come nell'integrazione di MatBit; gli endpoint predefiniti sono sovrascrivibili con le variabili `WSO2_*_URL`. Le credenziali di MatBit non vengono copiate.

Il cookie applicativo è HttpOnly e SameSite=Lax, Secure su HTTPS; nel database viene conservato soltanto l'hash del token casuale di sessione. Le sessioni durano sette giorni; il logout revoca la sessione locale.

Le identità di accesso sono in `user_identities` (provider, subject, ultima email e se è verificata); `save_login` cerca l'identità e, se è nuova e l'email è verificata, la aggiunge all'unico utente che ha un'identità con la stessa email verificata (`linked_user`, confronto senza maiuscole in Python perché la collazione del database ignorerebbe anche gli accenti). Ogni sessione ricorda il provider con cui è stata aperta, mostrato nella barra superiore. Il downgrade della migrazione `0027` si rifiuta se un utente ha più identità.

I log del callback OAuth indicano la fase non riuscita (scambio del codice, lettura del profilo, validazione) e il codice d'errore OAuth soltanto se è uno di quelli standard, senza codici, token, state o dati del profilo.

Solo i provider completamente configurati vengono mostrati nella pagina di accesso. Non è previsto un accesso anonimo di sviluppo. I test con provider simulati non sostituiscono la verifica reale, in particolare per le impostazioni del client UniPi.

Tutte le richieste GraphQL richiedono una sessione autenticata o un token API; l'unica pagina dati pubblica è quella delle risposte giuste (`/r/{codice}`), soltanto se il docente l'ha attivata. Ogni POST, logout compreso, richiede l'intestazione `X-Gradient-Request: 1` e, se presente, un'`Origin` corrispondente ad `AUTH_BASE_URL`. L'editor GraphiQL su `/graphql` invia automaticamente questa intestazione e va aperto tramite l'origine frontend dopo il login. In sviluppo Vite inoltra `/graphql`, `/auth`, `/exams` e `/r/` al backend locale, senza configurazioni CORS.

### Token API

Le richieste con `Authorization: Bearer gradient_…` sono autenticate dal token, che sostituisce il cookie: un token non valido, scaduto o revocato produce 401 anche in presenza di una sessione valida. Non richiedono `X-Gradient-Request` né il controllo dell'`Origin`, perché il browser non allega da solo l'intestazione Authorization e quindi non c'è rischio CSRF.

```bash
curl https://gradient.example.org/graphql \
  -H "Authorization: Bearer $GRADIENT_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"query": "{ courses { id name academicYear } }"}'
```

Il segreto (`gradient_` seguito da 32 byte casuali) è restituito soltanto da `createApiToken`; il database conserva lo SHA-256, come per le sessioni. Per i token in sola lettura l'estensione Strawberry `ReadOnlyTokens` rifiuta qualsiasi mutation prima dell'esecuzione, con codice `READ_ONLY_TOKEN`, anche se la mutation non modifica dati (per esempio `previewCsv`). `apiTokens`, `createApiToken` e `revokeApiToken` rispondono `SESSION_REQUIRED` se chiamate con un token. `last_used_at` viene aggiornato al più una volta l'ora per evitare una scrittura a ogni richiesta. I token scaduti restano nell'elenco finché non vengono revocati.

## Contratto GraphQL

Il contratto è dichiarato in `gradient/schema.py` ed esportato in [schema.graphql](schema.graphql) con `make schema`. Le operazioni frontend sono in `frontend/src/api.ts`; i test ne verificano la validità rispetto allo schema e controllano che il file esportato sia aggiornato.

Le operazioni disponibili sono `me` (profilo autenticato), `courses`, `courseTables`, `studentRows`, `tableColumns`, `tableViews`, `createCourse`, `createTable`, `updateTable`, `deleteTable`, `addStudent`, `deleteStudents`, `addColumn`, `updateColumn`, `deleteColumn`, `setCell`, `setCells`, `saveTableView`, `deleteTableView`, `tableFilterRows`, `exercises`, `exercise`, `exerciseHistory`, `exercisePreview`, `saveExercise`, `linkExercise`, `setExerciseRevision`, `deleteExercise`, `courseTeachers`, `courseInvitations`, `invitationPreview`, `createCourseInvitation`, `revokeCourseInvitation`, `acceptCourseInvitation`, `leaveCourse`, `deleteCourse`, `exams`, `exam`, `examExerciseRevisions`, `createExam`, `updateExam`, `deleteExam`, `addExamExercises`, `updateExamExercise`, `reviseExamExercise`, `removeExamExercise`, `reorderExamExercises`, `generateExamVariants`, `deleteExamVariants`, `createVariantSubmissions`, `createTableSubmissions`, `addExamSubmission`, `updateExamSubmission`, `deleteExamSubmissions`, `examRecordPreview`, `recordExamResults`, `setExamAnswersLink`, `examScans`, `examScan`, `scanSheetImage`, `reviewScanSheet`, `confirmScanSheet`, `deleteExamScan`, `previewCsv`, `importCsvTable`, `previewCsvIntoTable` e `importCsvIntoTable`. `Exercise.id` è il riferimento d'archivio e `revisionId` la revisione puntata; `Exercise.courseId` indica il corso del contenitore (null nell'archivio personale). `exercises(courseId:)` elenca gli esercizi del corso, `saveExercise` con `courseId` li crea lì (soltanto alla creazione), e il `kind` di `saveExercise` e `reviseExamExercise` può cambiare il tipo in una nuova revisione; `linkExercise` aggiunge un riferimento alla stessa revisione nell'archivio personale o negli esercizi di un altro corso. `setExerciseRevision` sposta il riferimento su un'altra revisione visibile dello stesso albero (per esempio una ritoccata in un compito, oppure una precedente), senza creare revisioni e senza cambiare gli altri riferimenti né i compiti. `ExamExercise.courseSourceId` è, come `sourceId` per l'archivio personale, il riferimento dello stesso albero negli esercizi del corso del compito; `ExamExercise.revisionId` e `newerCount` indicano la revisione usata dal compito e quante versioni più recenti visibili esistono. `updateExamExercise` accetta `revisionId` (una revisione visibile dello stesso albero) e, per compatibilità, `refresh` (la più recente visibile); `reviseExamExercise` crea una revisione figlia per il solo compito. `previewCsvIntoTable` e `importCsvIntoTable` caricano il CSV in una tabella esistente: `Store.plan_merge` confronta le righe per matricola sia nell'anteprima sia nel salvataggio, che ricalcola tutto e modifica le righe tramite l'ORM, così lo storico registra lo stato precedente. Nelle differenze i flag valgono `true`/`false` e il vuoto è `null`. `updateColumn.kind` fra voto o numero e testo o codice riscrive le celle (`Store.change_kind`, `number_to_text`, `text_to_number`); se la conversione perde qualcosa fallisce con `CONFIRMATION_REQUIRED` e un messaggio che lo descrive, senza modificare nulla, e la si ripete con `confirm: true` dopo la conferma dell'utente. La stampa dei compiti e il caricamento delle scansioni usano invece le route HTTP descritte in «Stampa» e «Lettura ottica». Le operazioni frontend possono comporre frammenti condivisi (`ROW`, `COLUMN`, `VIEW`, `REVISION` in `api.ts`), espansi dal test del contratto.

`setCell` riceve il testo digitato e lo interpreta sul server secondo il tipo della colonna (`gradient/cells.py`): voti con virgola o punto e modificatori `+`, `-`, `L` o «e lode», flag `sì/no` (anche `s/n`, `x`, `1/0`), testo. Nelle colonne voto si accettano anche gli stati della colonna (`config["states"]`, coppie parola e abbreviazione, `GradeScale.state`): la cella ha allora soltanto `text_value` con la parola, che il vincolo CHECK già ammette senza migrazione, e `cell_value` delle formule la tratta come vuota; `Cell.display` è la parola, la griglia mostra l'abbreviazione. Il testo vuoto svuota la cella. Sulle colonne anagrafiche aggiorna i campi della riga; DSA e DIS restano a due stati. La risposta contiene la riga aggiornata con tutte le sue celle. Le mutazioni restituiscono errori di validazione con campo, codice e messaggio; l'importazione indica anche la riga del CSV. Gli ID inesistenti e le matricole duplicate vengono segnalati senza salvare righe parziali. Gli anni accademici accettano `2026/27` o `2026/2027` e vengono memorizzati nella forma completa. Matricole vuote diventano valori mancanti, mentre gli zeri iniziali vengono conservati.

### Aggiornamenti in tempo reale

Server-Sent Events (16 dicembre 2026). `GET /events/tables/{id}` (docenti del corso e utenti della condivisione, `Store.check_table_access`) e `GET /events/exams/{id}` (docenti, `Store.check_exam_access`) rispondono `text/event-stream` con un evento `change` senza dati a ogni modifica, un commento ogni 25 secondi per i proxy e `retry: 5000`; ogni 60 secondi la route ricontrolla sessione (o token) e accesso, e se non valgono più chiude lo stream: la riconnessione automatica del browser riceve 401 o 404 e si ferma. Autenticazione come le altre route (cookie o `Authorization: Bearer`); essendo GET senza effetti non richiede `X-Gradient-Request` (che `EventSource` non può inviare) e rifiuta soltanto un'`Origin` estranea. Gli avvisi non contengono dati: il client rilegge con GraphQL, così le colonne non condivise restano invisibili.

`gradient/changes.py` raccoglie gli argomenti (`table:{id}`, `exam:{id}`) in un listener `before_flush` di `HistorySession` dagli oggetti nuovi, modificati o eliminati (celle e membri o colonne delle condivisioni risalgono alla tabella, fogli scansionati al compito), li pubblica in `after_commit` e li scarta in `after_rollback`; le modifiche in blocco li segnano con `touch`. Per questo l'avanzamento delle scansioni (`_set_scan`) passa dall'ORM. Il distributore è in memoria: gli avvisi a uno stesso iscritto si accorpano (`asyncio.Event`). Con più processi Uvicorn servirebbe un canale comune, per esempio Redis pub/sub.

Il frontend assegna a ogni scheda un identificativo (`CLIENT_ID` in `api.ts`), inviato con le richieste GraphQL (`X-Gradient-Client`, salvato nelle sessioni dello Store) e con lo stream (`?client=`): una scheda non riceve gli avvisi delle proprie modifiche. `useLiveUpdates` (`frontend/src/live.ts`) apre lo stream soltanto con la scheda visibile, perché in HTTP/1.1 il browser apre al massimo sei connessioni verso lo stesso server, e rilegge dopo ogni riapertura; `stableRead` rimanda la rilettura finché le mutation della scheda sono in corso e la ripete se ne termina una nel frattempo, così una rilettura non riporta valori precedenti a un salvataggio. Senza stream aperto, pagina del compito e della scansione ricaricano periodicamente durante la lettura, come prima.

Gli stream non finiscono da soli: Uvicorn si avvia con `--timeout-graceful-shutdown` (5 secondi nell'immagine, 2 in `make backend`), altrimenti arresto e ricaricamento attenderebbero la chiusura di tutte le pagine aperte. Il proxy HTTPS non deve trattenere le risposte nel buffer (la route invia `X-Accel-Buffering: no`, sufficiente per nginx) né chiudere connessioni inattive per meno di 30 secondi; il server di sviluppo Vite inoltra `/events` al backend.

### Errori del database

Le risposte GraphQL mantengono un messaggio generico e il codice `DATABASE_ERROR`. La diagnosi specifica viene scritta soltanto nei log del backend: servizio non raggiungibile, connessione interrotta, credenziali errate, permessi insufficienti, database inesistente o struttura da inizializzare o aggiornare. Se MariaDB non è raggiungibile, il log invita a verificare avvio, host e porta; `make migrate` viene suggerito quando mancano tabelle o colonne. Questi messaggi non riportano credenziali o dettagli grezzi del driver.

Gli errori operativi riconosciuti sono intercettati e producono un solo messaggio diagnostico, senza il traceback automatico di Strawberry. Gli errori imprevisti o non classificati mantengono il traceback per consentire il debug.

## Migrazioni

- `0002`: data e luogo facoltativi delle tabelle, corso di laurea del corso.
- `0003`: email e flag DSA/DIS delle righe, inizialmente vuoti/off.
- `0004`: utenti, sessioni e proprietario dei corsi; i corsi precedenti restano senza proprietario (dalla `0016` senza docenti).
- `0005`: definizioni delle colonne (`table_columns`), celle (`cells`) e viste personali (`table_views`). Aggiunge alle tabelle esistenti le sei colonne anagrafiche. Un vincolo CHECK impone che una cella presente abbia esattamente un valore; le celle vuote non sono memorizzate. Celle, colonne e viste sono eliminate in cascata con righe, tabelle e utenti. `last_used` usa i microsecondi per distinguere l'ultima vista usata.
- `0006`: archivio degli esercizi (`exercises`, `exercise_variants`), eliminato in cascata con l'utente.
- `0007`: token API personali (`api_tokens`), con hash univoco, eliminati in cascata con l'utente.
- `0008`: compiti (`exams`), esercizi copiati (`exam_exercises`, con le varianti in un campo JSON) e codici compito (`exam_codes`), eliminati in cascata con il corso. `source_id` e `row_id` diventano NULL quando l'esercizio d'archivio o la riga studente vengono eliminati; la copia e i dati anagrafici del codice restano. Il numero del codice è univoco per compito.
- `0009`: intestazione Typst, data e tempo a disposizione facoltativi dei compiti (`exams.header`, `exams.date`, `exams.duration_minutes`). In `updateExam` questi campi, se assenti, restano invariati; data e tempo `null` li tolgono.
- `0010`: opzione di correzione con caselle complementari (`exams.complement_correction`, attiva per impostazione predefinita).
- `0011`: stampe dei compiti (`exam_prints`) con gli identificatori dei codici stampati e le coordinate delle caselle per codice, eliminate in cascata con il compito e insieme ai codici.
- `0012`: scansioni (`exam_scans`, con stato, avanzamento e stampa usata) e fogli letti (`exam_scan_sheets`, con ritaglio in MEDIUMBLOB), eliminati in cascata con il compito.
- `0013`: storico (`history`) con stato precedente in JSON, data, utente, azione (`update` o `delete`), tabella MariaDB di provenienza (`source`), chiave del record (`record_id`, per le celle `row_id:column_id`), corso e tabella del corso. Senza chiavi esterne, perché le voci sopravvivono ai record eliminati.
- `0014`, `0015`: esercizi a risposta aperta e revisioni con contenitori (vedi «Revisioni degli esercizi»).
- `0016`: docenti del corso (`course_teachers`, chiave corso e utente) e inviti monouso (`course_invitations`, hash univoco del segreto, scadenza), eliminati in cascata con il corso; il proprietario di ogni corso diventa il primo docente e `courses.owner_id` viene rimossa. Il downgrade ripristina come proprietario il primo docente aggiunto.
- `0017`: note del corso (`courses.notes`, testo facoltativo), lette e scritte con `courseNotes` e `updateCourseNotes` e non esposte dal tipo `Course`, per non mostrarle nell'anteprima degli inviti.
- `0018`: codice del link pubblico con le risposte giuste (`exams.answers_token`, facoltativo e univoco, in chiaro), gestito con `setExamAnswersLink`.
- `0019`: stato del link delle risposte (`exams.answers_enabled`), separato dal codice, che non cambia più attivando o disattivando il link; i link già attivi restano attivi.
- `0026`: varianti del compito (`exam_variants`, al posto di `exam_codes`: codice facoltativo univoco per compito, composizione, studente previsto, coordinate delle caselle `bubbles` e `printed_at` dell'ultima stampa, al posto di `exam_prints`) ed elaborati (`exam_submissions`: variante, studente con origine e scarto, studente nuovo, dati da aggiornare, risposte, punti degli esercizi aperti). I fogli scansionati perdono revisione e studente e ricevono `submission_id` (`SET NULL`); `exam_scans.print_id` è rimossa. La conversione è la funzione pura `plan`, verificata da `tests/test_variants_migration.py`; il downgrade ricostruisce codici, una stampa per compito e studenti dei fogli, perdendo varianti senza codice ed elaborati senza foglio.
- `0023`: dati anagrafici da aggiornare nella tabella per lo studente abbinato a un foglio anonimo (`exam_scan_sheets.student_update`, con la riga a cui si riferiscono), applicati da `recordScanResults.updateStudents`; dalla `0026` sono nell'elaborato.
- `0022`: dati corretti a mano dello studente nuovo di un foglio anonimo (`exam_scan_sheets.new_student`), usati dalla registrazione al posto della lettura.
- `0021`: colonne usate nell'ultima registrazione dei risultati (`exams.result_columns`, per dato), riproposte alla successiva.
- `0028`: condivisioni delle tabelle (`table_shares`, con nome), loro utenti (`table_share_members`), colonne in lettura o scrittura (`table_share_columns.write`) e inviti monouso (`table_share_invitations`, hash univoco), eliminati in cascata con la tabella, la colonna o l'utente (vedi «Condivisione delle tabelle»).
- `0029`: viste comuni ai docenti: toglie `user_id` e `last_used` da `table_views`, con nome univoco nella tabella. Conserva le viste dei docenti, rinominate se serve da `plan()` (provata da `tests/test_views_migration.py`), ed elimina quelle degli altri utenti. Il downgrade le assegna al docente da più tempo nel corso.
- `0030`: ogni compito appartiene a una prova (`exams.table_id` obbligatoria, senza `ON DELETE`) e la data sta soltanto in `course_tables`: toglie `exams.date`. `plan()` (provata da `tests/test_exam_tables_migration.py`) crea una prova per i compiti senza tabella e sposta le date; con date in conflitto si interrompe prima di modificare qualsiasi cosa. Con `GRADIENT_AUTO_MIGRATE=true` un conflitto impedisce l'avvio del container: prima dell'aggiornamento fare un backup e cercare i conflitti, che si risolvono con la versione precedente, con questa query, che non deve dare righe:

  ```sql
  SELECT t.id, t.name, t.date, GROUP_CONCAT(e.title, ' ', e.date SEPARATOR '; ') AS compiti
  FROM exams e JOIN course_tables t ON t.id = e.table_id WHERE e.date IS NOT NULL
  GROUP BY t.id, t.name, t.date
  HAVING COUNT(DISTINCT e.date) > 1 OR MAX(e.date <> t.date) = 1;
  ```

`tableViews` restituisce per prima la vista predefinita (`id` nullo, nome vuoto), calcolata e mai memorizzata, poi quelle salvate. La vista mostrata è stato del client (`TableData.view` in `frontend/src/TablePage.tsx`): ha l'identificativo di una vista salvata soltanto finché è uguale a essa (`sameSettings`), e `updateView` lo toglie. Il filtro non salvato si valuta con `tableFilterRows`. La vista con nome aperta è nell'indirizzo (`…/tabelle/{id}/vista/{id}`), aggiornato con `history.replaceState`. Anche le modifiche alle viste avvisano le pagine aperte sulla tabella.
- `0020`: tabella della prova collegata al compito (`exams.table_id`, facoltativa, `SET NULL` se la tabella viene eliminata) e usata dalla scansione (`exam_scans.table_id`); per ogni foglio ritaglio dell'intestazione, riconoscimento della scrittura, studente abbinato (`student_row_id`, `SET NULL`), tipo di abbinamento e scarto.

### Condivisione delle tabelle

`Store.require` resta il controllo «docente del corso» per tutte le operazioni. `Store.table_access` restituisce invece un `TableAccess` (docente, oppure unione delle condivisioni dell'utente: colonne leggibili e scrivibili) ed è usato soltanto dalle operazioni aperte alle condivisioni: `studentRows`, `tableColumns`, `tableViews` (soltanto la vista predefinita), `tableFilterRows`, `setCell`, `setCells` e `formulaPreview` (senza `columnId` per chi non è docente). `TableAccess.rows` riduce righe e celle alle colonne leggibili dopo aver valutato le colonne calcolate su tutti i dati; i campi anagrafici non condivisi diventano `null`. Le viste e i filtri si validano sulle colonne visibili, ma le righe del filtro si calcolano con tutte le colonne. `TableColumn.access` (`READ`/`WRITE`) e `computed` valgono per tutti; `formula` è restituita soltanto ai docenti. La gestione (`tableShares`, `createTableShare`, `updateTableShare`, `deleteTableShare`, `createShareInvitation`, `revokeShareInvitation`, `removeShareMember`) è riservata ai docenti e alla sessione del browser, come `acceptShareInvitation` e `leaveSharedTable`; `sharedTables` e `shareInvitationPreview` servono a chi riceve le condivisioni. Gli inviti dei docenti e delle condivisioni condividono `Store.add_invitation` e `Store.find_token`. Chi esce dall'ultima condivisione di una tabella perde le proprie viste (`drop_orphan_views`). Nel frontend la pagina della tabella è la stessa (`#/condivise/{id}` per le tabelle condivise, senza le funzioni di gestione), le condivisioni si gestiscono da «Condivisioni…» (`frontend/src/Shares.tsx`) e gli inviti si accettano da `#/condivisione/{token}`.

### Storico

`gradient/history.py` registra lo storico in un evento `before_flush` della sessione (`HistorySession`, usata da tutte le sessioni di `Database`) per i modelli `Course`, `CourseTable`, `StudentRow`, `TableColumn` e `Cell`: gli oggetti modificati o eliminati tramite l'ORM producono una voce con i valori precedenti, letti dalla history degli attributi senza accedere al database. Lo Store usa `Database.sessions_for(user_id)`, che indica l'utente nella sessione e vieta UPDATE e DELETE in blocco (`delete(Model)`, `update(Model)`) sui modelli tracciati, che sfuggirebbero all'evento: eliminare quindi con `session.delete`, per esempio tramite `Store.delete_all`, caricando prima le righe interessate perché lo storico vi trovi la tabella delle celle. Le cascate delle chiavi esterne di MariaDB non sono registrate: eliminare esplicitamente i record dipendenti tracciati.

## Compiti, varianti ed elaborati

`gradient/exams.py` contiene la generazione senza accesso al database: per ogni variante del compito la composizione (`layout`) elenca, posizione per posizione del foglio, l'esercizio copiato, l'indice della variante e la permutazione delle risposte, dove `options[i]` è l'indice nell'ordine scritto della risposta stampata con la lettera i. La chiave di correzione non è memorizzata: si ricava dalla composizione e dalle varianti copiate. La casualità usa `random.SystemRandom`; le varianti sono scelte a blocchi permutati, così restano bilanciate. La generazione avviene in un'unica transazione e assegna i codici liberi più bassi da 101; una generazione concorrente sullo stesso compito fallisce sul vincolo di unicità del numero invece di duplicare i codici.

Lo stato della variante non è memorizzato: è in uso se ha elaborati (`Store.variants_in_use`). `release_variants` elimina le varianti, tutte inutilizzate, prima di un cambio di struttura degli esercizi, o rifiuta con `EXAM_LOCKED`; `ensure_compatible`, per le revisioni, controlla ogni variante con `layout_fits` (`gradient/revisions.py`) ed elimina soltanto le varianti inutilizzate per cui la revisione non va bene, o rifiuta con `EXAM_LOCKED` se ce n'è una in uso; l'interfaccia ripete lo stesso controllo (`brokenVariants` in `frontend/src/ExamPage.tsx`) per avvisare soltanto quando serve. `Store.save_exam_print` registra dopo ogni PDF le coordinate delle varianti stampate: aggiorna quelle inutilizzate, rifiuta con `LAYOUT_CHANGED` (409 dalla route) se una variante in uso avrebbe caselle diverse (tolleranza 0,01 mm), con `final` crea gli elaborati senza dati (`add_variant_submissions`) e ricollega i fogli in attesa; senza varianti, nel modello A3 crea la variante unica senza codice (`single_layout`). `single_variant` restituisce o crea la variante unica per `addExamSubmission` senza variante e `createTableSubmissions`. Gli elaborati hanno le risposte in `answers` (una lettera per domanda della risposta multipla, controllate da `checked_answers`) e i punti in `points` (`{id dell'esercizio del compito: "7+"}`, controllati da `checked_points` con `parse_grade` e i modificatori `+`, `-`, `L` entro il punteggio dell'esercizio). `apply_submission_student` è l'unico punto che scrive lo studente dell'elaborato, sia dalla pagina del compito (`updateExamSubmission.student`) sia dalla revisione dei fogli (`confirmScanSheet`, `assignScanSheetStudent`). `deleteExamSubmissions` rifiuta con `HAS_DATA` gli elaborati con dati senza `withData` e scollega i loro fogli; `deleteExamVariants` rifiuta con `IN_USE` le varianti in uso e, senza `variantIds`, elimina tutte le inutilizzate.

### Lettura ottica

`gradient/omr.py` legge le scansioni senza accesso al database: `render_pages` converte il PDF una pagina alla volta (pypdfium2, 200 dpi, scala di grigi); `Page` trova i quattro segni (confronto con un quadrato pieno circondato da bianco, su somme cumulative; ne bastano tre) e calcola la trasformazione da millimetri a pixel; `refine` la ricalcola sui baricentri di tutte le caselle del foglio, scartando quelle anomale; `read_sheet` legge il codice, prova anche il foglio capovolto, e normalizza l'annerimento di ogni casella tra le caselle vuote e quelle annerite in stampa del codice. Le coordinate delle caselle vengono dai `metadata` `<bubble>` del modello di stampa, interrogati nella stessa compilazione del PDF e salvati nella variante a ogni stampa (`Store.save_exam_print`); `Store.create_exam_scan` le passa alla scansione nel formato di `read_sheet`, per codice. L'allineamento fine non può spostare le caselle più di 1,5 mm rispetto ai segni: oltre, si aggancerebbero alla riga accanto della griglia, che ha passo 4,4 mm. I test (`tests/test_omr.py`) usano scansioni sintetiche: fogli generati, segni disegnati, rotazione e sfocatura.

`POST /exams/{id}/scans` (`gradient/scanning.py`) riceve il PDF come corpo `application/pdf`, con il nome del file facoltativo nell'intestazione `X-Filename` (codificato come URL), e risponde 202 con l'identificatore della scansione. Autenticazione e controlli sono quelli di GraphQL; un token in sola lettura non può caricare. Il file va in un file temporaneo, eliminato al termine. Un task asincrono nello stesso processo del backend legge le pagine una alla volta in un processo figlio dedicato (`TypstWorker` riusato, distinto da quello di Typst, limite di 60 secondi per pagina, chiuso dopo due minuti di inattività), salvando fogli e avanzamento; un lock serializza le scansioni. All'avvio le scansioni `queued` o `running` diventano `interrupted`; il controllo non impedisce l'avvio se MariaDB non risponde. Ogni foglio conserva risposte lette, dettagli per domanda, avvisi, l'elaborato che alimenta (`submission_id`) e un ritaglio JPEG a 150 dpi della zona con griglia e codice (miniatura della pagina se illeggibile), restituito in base64 da `scanSheetImage`. Dopo ogni foglio `Store.link_scan_sheet` lo collega al primo elaborato senza dati del suo codice non alimentato da un altro foglio, copiando le risposte se la lettura è pulita (`sheet_answers`); altrimenti il foglio resta senza elaborato e `link_issue` (`unknown`, `unused`, `taken`) e `linkChoices` guidano la revisione, che con `confirmScanSheet.link` sceglie un elaborato (gli altri fogli che lo alimentavano diventano `discarded`), un nuovo elaborato (`new`) o scarta il foglio (`discard`). Lo stato mostrato (`sheet_status`) si ricava da quello memorizzato e dall'elaborato. Chiave e punteggio si calcolano a ogni lettura dalle varianti e dallo schema attuali del compito (`submission_score`). In sviluppo Vite inoltra `/exams` al backend; se dopo un riavvio di Vite le richieste a `/exams` ricevono la pagina HTML, riavviare `make dev`.

### Riconoscimento della scrittura

`gradient/handwriting.py` ritaglia cognome, nome e matricola dall'intestazione del foglio registrato, a posizioni fisse del modello A4 (`FIELDS_MM`, da tenere allineate a `field` in `exam_template.typ`), in una pagina ridisegnata a 300 dpi con la trasformazione della lettura ottica scalata; toglie la linea stampata conservando i tratti che la attraversano, e restituisce i PNG dei campi e un JPEG dell'intestazione (`header_image`, letto con `scanSheetHeaderImage`). Se `OCR_URL` è configurato e il compito ha una tabella, `process_scan` invia i campi dei fogli con codice anonimo al servizio (`POST /read`, token facoltativo `OCR_TOKEN` come Bearer, timeout `OCR_TIMEOUT_SECONDS`) e salva lettura e punteggi in `exam_scan_sheets.handwriting`; un errore del servizio lascia sul foglio un avviso e un log senza dettagli. Alla fine `Store.match_exam` applica `match_sheets` ai fogli collegati a elaborati anonimi del compito non scelti a mano: somma sui tre campi della log-probabilità del valore dello studente, non meno di `-MISMATCH` (8), abbinamento automatico con scarto dal secondo di almeno `MARGIN` (5); se più fogli indicano lo stesso studente resta automatico soltanto quello che supera gli altri di almeno `MARGIN`. `assignScanSheetStudent` sceglie a mano lo studente dell'elaborato del foglio (`manual`) o torna alla proposta (`automatic`) e riabbina gli altri, escludendo gli studenti scelti a mano. I test del matching sono in `tests/test_handwriting.py`; il flusso su MariaDB (`tests/test_scans.py`) sostituisce il servizio con una funzione simulata.

### Registrazione dei risultati

`gradient/formulas.py` contiene le colonne calcolate e i filtri delle viste: catalogo delle funzioni con i tipi di argomenti e risultato (`FUNCTIONS`, esposto da `formulaFunctions`; `SAME` per «Se», `ANY` per «È vuoto», «Testo» e «Concatena»), `validate(tree, column_id, columns, expected)` che controlla anche i tipi, conversione fra l'albero memorizzato in `config["formula"]` e la lista piatta di nodi del contratto (`Formula`, `FormulaInput`: gli argomenti sono indici), validazione rispetto alle colonne della tabella e ai cicli, calcolo con `Fraction`. «Testo» e «Concatena» ricevono le colonne come testo della tabella (`cell_text`, `RowContext.text`: modificatore attaccato, parola degli stati, punto decimale) e gli altri valori convertiti con `to_text`; il separatore di «Concatena» è soltanto una comodità dell'editor (`ConcatView`, `separatorOf`), che lo riconosce quando gli argomenti dispari sono tutti lo stesso testo proposto. `Store.with_computed` aggiunge alle righe restituite da `studentRows`, `setCell`, `setCells` e `addStudent` le celle calcolate (`ComputedCell`), che non si memorizzano; `formulaPreview` calcola una formula non salvata su alcune righe per l'editor (`frontend/src/FormulaEditor.tsx`), con `type` per il tipo del risultato e, per le formule sì/no, il numero di righe in cui dà sì (`matchCount`). Il filtro della vista è in `table_views.row_filter`: `Store.with_matches` calcola `View.matching_rows` con `formulas.matches` a ogni lettura o salvataggio della vista; un filtro che non è più valido, per esempio perché usa una colonna eliminata, si ignora. Il client mostra soltanto le righe di `matchingRows`, più quelle aggiunte nella sessione, finché la vista non si rilegge.

`frontend/src/SubmissionList.tsx` è l'elenco unico degli elaborati, usato dalla pagina del compito e, con `scanId`, da quella della scansione: unisce gli elaborati del compito (`exam.submissions`) con i fogli di tutte le sue scansioni (`examSheets`, con `scanId`), collegati tramite `ExamSubmission.sheetId`; i fogli non collegati a un elaborato sono righe a sé. Dopo la revisione di un foglio ricarica i fogli e chiede alla pagina di ricaricare il compito; durante la lettura di una scansione la pagina cambia `version` per ricaricarli.

`gradient/recording.py` definisce i dati registrabili (`FIELDS`: codice, risposte, risposte attese come codice; punteggio come voto; esatte, sbagliate, vuote come numero), i valori di un elaborato (il codice della variante unica è vuoto e non si scrive), i nomi proposti e il confronto con le celle. `Store.exam_record_plan` calcola per la tabella del compito (`exams.table_id`, obbligatoria) le colonne scelte o proposte, i valori per elaborato con risposte con lo stato di ogni cella (`new`, `same`, `different`) e gli elaborati esclusi; lo usano sia `examRecordPreview` sia `recordExamResults`, che nella stessa transazione crea le colonne, aggiunge gli studenti nuovi indicati e scrive con `set_custom` (storico). Le celle `different` si scrivono soltanto con `overwrite`. Un elaborato è di uno studente nuovo se `student_match` è `new`; dopo l'aggiunta diventa `manual` con la nuova riga (i personali restano `personal`). Il punteggio è copiato, non ricalcolato: la tabella non dipende dal compito.

Il servizio `ocr/app.py` non accede al database: riceve immagini e valori candidati e, per ogni campo, restituisce la lettura libera (beam search a 4; per la matricola soltanto cifre) e la log-probabilità dei 20 valori più vicini alla lettura per distanza di edit, normalizzata su di essi; nomi in maiuscolo e con iniziali maiuscole, vocali accentate anche senza accento e con apostrofo. Le proiezioni dell'immagine nell'attenzione incrociata si calcolano una volta per campo e la cache si estende al lotto come vista (`expand`), non come copia. Elabora una richiesta alla volta. Il modello si carica alla prima richiesta (circa 1 s dalla cache locale) e si libera dopo `OCR_IDLE_SECONDS` senza richieste (600): inattivo il servizio occupa circa 250 MB, con il modello circa 1,4 GB. `OCR_THREADS` (4) fissa i thread di PyTorch. Per lo sviluppo:

```bash
cd ocr && uv sync && uv run uvicorn app:app --port 8001
```

e `OCR_URL=http://127.0.0.1:8001` nel `.env` del backend. Il modello si scarica alla prima esecuzione nella cache di Hugging Face; nell'immagine (`docker build -t gradient-ocr ocr`) si scarica durante la build e a runtime il servizio non accede a Internet. Il workflow `.github/workflows/docker-ocr.yml` pubblica `paolini/gradient-ocr:vX.Y.Z` e `:main` quando cambia `ocr/` su `main` (o a mano), con la versione di `ocr/pyproject.toml` e tag versionati immutabili come per l'immagine principale.

### Revisioni degli esercizi

`gradient/revisions.py` raccoglie le query ricorsive (`WITH RECURSIVE`) sugli alberi delle revisioni. `teaching_courses(user_id)` è l'unico punto che definisce, tramite `course_teachers`, i corsi in cui l'utente insegna. `visible_revisions(user_id)` parte dai riferimenti dei contenitori accessibili (`accessible_containers`: il personale e quelli dei corsi in cui insegna) e dagli esercizi dei compiti di quei corsi, e risale ai padri; `descendants` e `ancestors` scendono e salgono da una revisione, `roots` trova la radice dell'albero. Le discendenti vanno sempre filtrate con `visible_revisions`; gli antenati di una revisione visibile sono visibili per definizione.

Nello Store l'identificativo di un esercizio d'archivio è quello del riferimento (`ContainerRef`), mentre il contenuto è quello della revisione; le operazioni sugli esercizi restituiscono `ArchiveExercise` (riferimento, revisione e corso del contenitore). `container_for` restituisce il contenitore personale o quello di un corso in cui l'utente insegna (`require_teaching`), creandolo al primo esercizio. `save_exercise` crea una figlia soltanto se `same_content` è falso; il tipo fa parte del contenuto. `link_exercise` rifiuta un albero già presente nel contenitore di destinazione. `exam_items` restituisce gli esercizi del compito con il contenuto della revisione e, come `source_id` e `course_source_id`, il riferimento più recente dello stesso albero nell'archivio personale e negli esercizi del corso.

La migrazione `0015` calcola la conversione con la funzione pura `plan`, verificata da `tests/test_revision_migration.py`; il downgrade ricostruisce gli esercizi dai riferimenti personali, perdendo la storia. Senza `relationship` SQLAlchemy non garantisce l'ordine degli INSERT tra revisione e riferimento: la revisione si scrive con un `flush` prima del riferimento. I valori estratti dal JSON hanno collazione binaria, quindi la ricerca li confronta in minuscolo.

### PDF e copia di una vista

`POST /tables/{id}/pdf` (`gradient/table_pdf.py`, modello `gradient/table_view.typ`) impagina in PDF le celle inviate dal client, senza leggere la tabella: ordine, filtro, selezione, valori e colori sono quelli della griglia e non si ricalcolano sul server. L'accesso si controlla con `Store.check_table_access`, quindi vale anche per le condivisioni e per i token API; con il cookie richiede `X-Gradient-Request: 1`. I testi arrivano al modello come stringhe JSON e non sono interpretati come Typst. Il modello misura la tabella per scegliere orientamento e corpo del testo.

`frontend/src/viewContent.ts` prepara il contenuto comune e i formati degli appunti (HTML con stili nelle celle, testo con tabulazioni, testo allineato, Markdown), a partire da `exportValues` di `columns.ts`, lo stesso del CSV; le finestre sono in `frontend/src/ViewExport.tsx`. La copia usa `navigator.clipboard`, disponibile soltanto in HTTPS o su localhost.

### Link pubblico delle risposte

`createExamAnswersLink(examId)` crea il link disattivato, se manca; `setExamAnswersLink(examId, enabled)` lo attiva o disattiva (`Exam.answersEnabled`) senza cambiarne il codice, creandolo se manca; `deleteExamAnswersLink(examId)` toglie codice e attivazione. Un link disattivato e uno inesistente rispondono allo stesso modo. Il codice (`Exam.answersToken`, cinque sillabe da `ANSWERS_CONSONANTS` e `ANSWERS_VOWELS` in `gradient/services.py`, scelte con `secrets`) è memorizzato in chiaro. `GET /r/{codice}?codice={codice compito}` (`gradient/answers.py`) è l'unica route dati senza autenticazione: `Store.public_answers` lavora senza utente, normalizza il codice in minuscolo, rifiuta senza interrogare il database i codici malformati e ricava la chiave con `answer_key` dalle revisioni puntate dal compito. La pagina è HTML generato dal server, senza JavaScript, con `Cache-Control: no-store`, `X-Robots-Tag: noindex`, `Referrer-Policy: no-referrer` e una CSP restrittiva; un link inesistente o disattivato risponde 404, un errore del database 503 con messaggio generico e diagnosi nei log. Non c'è limitazione dei tentativi: con 60⁵ (circa 7,8·10⁸) codici possibili indovinare un link attivo richiede moltissime richieste. In sviluppo Vite inoltra anche `/r/` al backend.

`GET /exams/{id}/answers-qr` (`gradient/printing.py`, stessi controlli di accesso della stampa) restituisce il foglio A4 con il QR e l'elenco codice compito → risposte, anche con il link disattivato; senza link risponde 409 `NO_ANSWERS_LINK`. L'indirizzo è costruito da `AUTH_BASE_URL`. `gradient/answers_sheet.py` calcola con segno la matrice del QR (correzione M, zona di rispetto di quattro moduli), passata a Typst come tratti neri, e la disposizione: il lato del QR scende da 170 a 90 mm finché l'elenco, in DejaVu Sans Mono su più colonne lette dall'alto in basso, sta nella pagina con caratteri di almeno 6 pt, poi 5 e infine 4,5 pt; le costanti di larghezza e interlinea devono coincidere con quelle del modello `gradient/answers_qr.typ`. Se l'elenco non sta, o se il PDF compilato ha più di una pagina, la route risponde 422 `SHEET_OVERFLOW`.

### Soluzioni e testo degli esercizi

`GET /exams/{id}/solutions` (`gradient/printing.py`, stessi controlli di accesso della stampa) restituisce il PDF A4 delle soluzioni; con `practice=true` quello del testo degli esercizi («Testo esercizi»). `solutions_document` in `gradient/exams.py` prepara `data.json` e i frammenti Typst (testi, risposte e soluzioni, con etichette per i messaggi d'errore come nella stampa) per il modello `gradient/exam_solutions.typ`, compilato con `render_exam_pdf` (il modello emette un `<summary>` vuoto). Nelle soluzioni e nel testo degli esercizi le risposte si mescolano allo stesso modo con `random.Random(exam.id)`, rispettando `fixed_options`. Un compito senza esercizi risponde 422 `NO_EXERCISES`. `GET /exams/{id}/solutions/typst` (con lo stesso `practice`) restituisce lo stesso sorgente in uno ZIP (`typst_zip`, condiviso con `GET /exams/{id}/typst`). Le route non dipendono dal modello di stampa né dalle varianti e non scrivono nel database.

### Stampa

`GET /exams/{id}/pdf` (`gradient/printing.py`) restituisce il PDF di tutte le varianti (`unprinted=true`: soltanto quelle mai stampate), con `Cache-Control: no-store`, e registra nelle varianti le posizioni delle caselle; gli elaborati si creano a parte con `createVariantSubmissions` («Rendi definitive», varianti stampate senza elaborati), e `addExamSubmission` rifiuta le varianti mai stampate (`NOT_PRINTED`). Usa la stessa autenticazione di GraphQL: con il cookie richiede `X-Gradient-Request: 1` e l'eventuale `Origin` corretta, con un token API Bearer no. Gli errori sono JSON con `detail` e `code`: 404 `NOT_FOUND`, 422 `NO_CODES`, `TYPST_ERROR`, `SHEET_OVERFLOW`, `TEMPLATE_MISMATCH` (esercizi non adatti al modello del compito) o `INVALID_INPUT`, 409 `LAYOUT_CHANGED` o `CONFLICT`. Il parametro `paper` (`a3` predefinito oppure `a4`) vale soltanto per il modello A3. In sviluppo Vite inoltra anche `/exams` al backend.

`GET /exams/{id}/typst` («Scarica Typst», stessi parametri, autenticazione e controlli del PDF) restituisce il sorgente dello stesso PDF in uno ZIP. I nomi dei file scaricati (`file_stem`) iniziano con la data del compito in formato inverso, se indicata, seguita dal titolo in ASCII minuscolo (`2027-01-20-primo-scritto.pdf`), così in un elenco sono in ordine cronologico; lo stesso prefisso vale dentro lo ZIP (`typst_zip`), perché i sorgenti di compiti diversi possano stare nella stessa cartella: `{stem}.typ` (il modello), `{stem}.json` (i dati), la cartella `{stem}/` con un file `.typ` per ogni testo del docente e `{stem}-LEGGIMI.txt`; si compila con `typst compile {stem}.typ`. I modelli leggono `data.json` e includono i testi dalla cartella `data.dir` (vuota nella compilazione di Gradient): nello ZIP `typst_zip` sostituisce il nome del file dei dati nel modello e imposta `dir`. Non compila nulla e non registra coordinate: la lettura ottica continua a usare quelle dell'ultimo PDF scaricato da Gradient, e i fogli stampati da un sorgente modificato possono non essere leggibili. I pacchetti importati dagli esercizi non sono inclusi: il compilatore del docente li scarica. `prepare` in `gradient/printing.py` prepara dati e frammenti per entrambe le route. Con il modello A3 e `paper=a3`, `flip_back=true` ruota di 180° il retro dei fogli (`data.flip_back`, ignorato con `paper=a4`); il frontend ricorda la casella in `localStorage` (`gradient.flipBack`).

Il modello è `gradient/exam_template.typ`. Nei modelli di stampa tutte le scritte sono nere, comprese le lettere nei cerchi: le stampanti retinano il grigio e il testo piccolo diventa illeggibile (decisione dell'11 dicembre 2026). Le lettere nere alzano di poco il livello dei cerchi vuoti (al massimo circa 0,07 sulla scala normalizzata, contro la soglia di 0,2 per le risposte incerte). `print_document` in `gradient/exams.py` scrive i dati in `data.json` (nomi e matricole sono stringhe JSON e quindi stampati come testo, senza essere interpretati da Typst) e ogni testo del docente in un frammento separato, con un nome che nei messaggi d'errore diventa esercizio, variante e campo. La compilazione usa lo stesso processo isolato dell'anteprima, con limite di 180 secondi; un compito con alcune decine di codici e grafici cetz richiede circa un secondo. Dopo la compilazione il backend interroga il documento (`<summary>`) per conoscere le pagine di ogni codice e rifiuta il PDF se un codice supera la pagina. Un esercizio resta indiviso solo se sta nella colonna: se è più alto si divide, così lo sforamento risulta dal conteggio delle pagine invece di finire tagliato fuori dal foglio.

`GET /exams/{id}/submissions/{submissionId}/pdf` (`submission_pdf`) restituisce il foglio della variante di un elaborato, `inline` per aprirlo nel browser, senza registrare stampe. Con il modello A4 `PrintSheet.review` (preparato da `review_data` in `gradient/exams.py`) aggiunge al foglio il riepilogo, che sostituisce le istruzioni, e per ogni domanda la posizione della giusta, quella data e lo stato; senza `review` nel foglio di `data.json` il modello stampa come prima. Il frontend apre il PDF con `openPdf` (`frontend/src/common.tsx`), che apre la scheda durante il clic perché il browser non la blocchi.

Il modello A3 è `gradient/exam_open_a3.typ`, preparato da `open_print_document`. Ogni pagina logica è un riquadro A4 ritagliato: se il contenuto misurato supera l'altezza disponibile, il documento registra la pagina in `<overflow>` e il riepilogo `<summary>` elenca le pagine che sforano, invece delle pagine per codice. Con `paper: "a3"` due riquadri affiancati formano ogni facciata A3 orizzontale (4|1, poi 2|3). Il modello A3 non contiene caselle e la stampa registra soltanto la data nelle varianti. Senza varianti la route passa al modello un solo foglio senza codice con la prima variante e crea la variante unica. Gli esercizi aperti hanno `options` vuoto e `correct` null, nell'archivio e nelle copie del compito; `choice_items` in `gradient/exams.py` filtra le posizioni a risposta multipla per chiave, revisione manuale e lettura ottica.

## Compilazione Typst

`gradient/typst_render.py` compila i testi con il pacchetto Python `typst` in un processo figlio dedicato (`spawn`), una compilazione alla volta, con tempo massimo di 20 secondi; oltre il limite, o in caso di crash, il processo viene terminato e ricreato, e viene comunque riavviato ogni 50 compilazioni. Il processo occupa circa 50-90 MB (misurati nel container, con cetz-plot): si chiude dopo 5 minuti di inattività e si ricrea alla compilazione successiva, che richiede circa un secondo. Nel processo figlio le variabili di proxy puntano a un indirizzo inesistente: Typst non può scaricare pacchetti nemmeno con import costruiti dinamicamente, mentre il resto del backend (OAuth) non è influenzato. Prima della compilazione gli import testuali sono confrontati con `ALLOWED_PACKAGES` per dare un messaggio chiaro.

Ogni frammento (testo, risposte) è scritto in un file separato in una cartella temporanea che fa da radice del documento: Typst non legge file esterni e gli errori indicano il campo. Si usano soltanto i font inclusi in Typst. I pacchetti approvati sono in `gradient/typst_packages/` (vedere il README della cartella), copiati nell'immagine con il codice.

L'anteprima restituisce SVG, che il frontend mostra come immagini (`data:` URL) senza inserirli nel DOM. Il serializzatore JSON del motore SQLAlchemy non codifica i caratteri non ASCII, così la ricerca trova anche parole accentate nelle risposte.

## Test

```bash
make check    # compatibilità delle dipendenze Python e controllo dei tipi frontend
make test     # contratto, configurazione e validazione, senza database
make test-db  # integrazione sulla MariaDB configurata, dopo make migrate
```

I test di integrazione creano corsi temporanei e rimuovono soltanto i propri dati al termine. Verificano persistenza tra istanze dell'applicazione, unicità delle matricole per tabella, più matricole mancanti, indipendenza dei nomi tra tabelle, rollback dell'importazione, rimozione atomica di studenti limitata alla tabella, impostazione atomica di un valore su più righe, eliminazione di una tabella con righe, colonne e viste senza effetti sulle altre tabelle né sui codici personali dei compiti, storico delle modifiche e delle eliminazioni con valori precedenti, utente, corso e tabella, sessioni reali, separazione degli account con la stessa email, isolamento dei corsi, logout e scadenza, token API completi e in sola lettura, revoca e scadenza dei token, preparazione dei compiti con copia indipendente dall'archivio, blocco degli esercizi con codici generati, generazione di codici personali e anonimi con chiave coerente, isolamento dei compiti tra utenti, scaricamento del PDF con i relativi errori, e lettura ottica completa (`tests/test_scans.py`): stampa, scansione sintetica, caricamento, elaborazione in background, punteggi, revisione, pagine illeggibili e isolamento. La generazione dei codici e la stampa (corrispondenza tra composizione e documento, sforamento del foglio, errori Typst per frammento) hanno anche test senza database (`tests/test_exam_generation.py`). Non creano né avviano database: utilizzare un database di sviluppo.

## Immagine Docker

Il [Dockerfile](Dockerfile) compila il frontend con Node e installa le dipendenze Python con `uv sync --locked --no-dev` in stadi separati. L'immagine finale contiene Python 3.14, ambiente virtuale, codice backend, migrazioni e frontend compilato; non contiene Node, dipendenze di sviluppo o configurazione locale. I file `.env*`, l'ambiente Python locale e gli output frontend locali sono esclusi dal contesto di build.

Il processo gira con UID/GID 10001 sulla porta 8000, con un singolo worker Uvicorn per contenere le connessioni database. FastAPI monta `frontend/dist` soltanto se presente, dopo le route API: in sviluppo, senza build, il backend espone soltanto API e controllo di salute.

`GET /healthz` verifica la risposta del processo senza accedere al database: uno stato healthy non garantisce la raggiungibilità di MariaDB, lo stato delle migrazioni o la configurazione OAuth.

Le intestazioni proxy non sono considerate da Uvicorn: URL OAuth e sicurezza dei cookie dipendono da `AUTH_BASE_URL`. I log di accesso Uvicorn sono disabilitati per evitare di registrare i codici OAuth nelle query delle callback.

### Migrazioni automatiche

Con `GRADIENT_AUTO_MIGRATE=true` l'entrypoint esegue `alembic upgrade head` prima di Uvicorn e avvia il server con `exec` soltanto se la migrazione riesce. Il valore predefinito è `false`; sono accettati anche `1`/`0` e `TRUE`/`FALSE`, mentre un valore diverso interrompe l'avvio. La variabile è letta dall'ambiente del container, non dal file `.env` tramite pydantic-settings.

Le migrazioni automatiche si applicano soltanto quando il comando da avviare è `uvicorn`; i comandi manuali, incluso `alembic upgrade head`, vengono eseguiti direttamente. Con più container applicativi, eseguire la migrazione una sola volta come passo separato.

### Pubblicazione su Docker Hub

Il workflow [.github/workflows/docker.yml](.github/workflows/docker.yml) costruisce e pubblica l'immagine `linux/amd64` a ogni push sul branch `main`. Legge la versione da `project.version` in `pyproject.toml` e pubblica la stessa build con i tag:

- `paolini/gradient:vX.Y.Z`;
- `paolini/gradient:main`.

Il workflow non esegue il deploy: il server può aggiornare il container da sé osservando il registro, per esempio con What's Up Docker, oppure si aggiorna a mano. Le migrazioni non sono automatiche, salvo `GRADIENT_AUTO_MIGRATE=true`.

La versione deve avere il formato `X.Y.Z`; una versione non valida interrompe il workflow prima della pubblicazione. I tag versionati sono immutabili: se `paolini/gradient:vX.Y.Z` esiste già su Docker Hub il workflow si interrompe senza pubblicare, e si interrompe anche se la verifica non riesce.

Branch: lo sviluppo quotidiano avviene su `develop`, branch predefinito del repository su GitHub, che non pubblica immagini. Per un rilascio, su `develop` si aggiornano la versione in `pyproject.toml` e il relativo `uv.lock`, si verificano `make check`, `make test`, `make test-db` e `make build`, poi si porta `develop` su `main` con un merge diretto in locale, di norma un avanzamento rapido, e si fa il push di `main`:

```sh
git switch main
git merge --ff-only develop
git push origin main
git switch develop
```

Servono i repository secret `DOCKERHUB_USERNAME` (utente con accesso a `paolini/gradient`) e `DOCKERHUB_TOKEN` (token con permesso di scrittura), configurati in **Settings → Secrets and variables → Actions**. Le action sono fissate a commit specifici e Buildx usa la cache di GitHub Actions, seguendo le [action ufficiali Docker](https://docs.docker.com/build/ci/github-actions/). Il workflow non distribuisce né riavvia l'applicazione sul server.

### Navigazione

Le breadcrumbs della barra (`frontend/src/TopBar.tsx`) vengono da `frontend/src/breadcrumbs.ts`: ogni pagina chiama `useBreadcrumbs([...])` prima di ogni ritorno anticipato, con `LOADING` per i nomi ancora in caricamento, e i segmenti dopo «Gradient» sono `{ label, href? }`; l'ultimo è il titolo della pagina e del documento. `useLeaveGuard(attivo, domanda)` fa chiedere conferma ai collegamenti della barra e del menu utente. Le pagine non hanno `<h1>`: i dettagli dell'ultimo segmento vanno in `detail`, mostrato più piccolo nella barra.

