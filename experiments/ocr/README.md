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

## Limiti e prossimi passi

- Le cifre MNIST sono pulite e centrate: una scansione reale, con penna, grafie diverse e rumore, può dare risultati peggiori. Il prossimo passo è misurare l'accuratezza su fogli reali scansionati, compilati con dati inventati per non usare dati di studenti.
- Non sono ancora stati provati cognome e nome, né le lettere delle risposte del quiz. Le risposte oggi si leggono dalle caselle annerite, verificate su fogli reali; il riconoscimento della scrittura sarebbe al più un aiuto per i fogli in revisione.
- Restano da decidere l'eventuale integrazione, le nuove dipendenze e la distribuzione del modello (download al build o inclusione nell'immagine; oggi Typst blocca i download a runtime).

## Esecuzione

L'esperimento ha un progetto uv separato, con il proprio lockfile e PyTorch per CPU. Dalla cartella `experiments/ocr`:

```sh
uv sync
uv run python mnist_strips.py microsoft/trocr-small-handwritten 100 --digits
uv run python mnist_strips.py microsoft/trocr-base-handwritten 60 --digits --samples /tmp/ocr-samples
```

Servono circa 1,2 GB per l'ambiente e una connessione a Internet al primo avvio: MNIST e i modelli si scaricano da Hugging Face nella cache locale. `--samples` salva la prima immagine di ogni configurazione; senza `--digits` il modello è libero di produrre qualunque testo.
