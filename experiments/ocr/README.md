# Esperimento: riconoscimento della scrittura a mano (OCR)

Script di prova, **non integrati nel codice in esecuzione**: Gradient non dipende da queste librerie e l'immagine Docker non include la cartella `experiments/`. Il riconoscimento integrato è il servizio facoltativo `ocr/` con `gradient/handwriting.py` (vedi DEVELOPMENT.md); questi script servono a valutare modifiche a modello, ritagli o regole di abbinamento.

## Script

- `mnist_strips.py`: matricole sintetiche di 6 cifre MNIST, scritte di seguito o in caselle, lette con TrOCR; misura matricole e cifre esatte.
- `sheet_fields.py`: ritaglia cognome, nome e matricola dall'intestazione dei fogli A4 di Gradient, registrando la pagina con i segni agli angoli come la lettura ottica.
- `read_sheets.py`: abbina i fogli agli studenti della tabella (lettura libera ed elenco chiuso dei valori della tabella, vedi la docstring) e, con un riferimento, valuta gli abbinamenti.

Nessun dato degli studenti va nel repository: scansioni, elenchi, riferimenti e risultati stanno fuori.

## Indicazioni emerse

- Serve `microsoft/trocr-base-handwritten`: il modello piccolo sbaglia troppe cifre. Con `--digits` il decodificatore ammette soltanto cifre.
- I bordi delle caselle stampate vengono letti come «1»: niente caselle attorno alle cifre, o in un colore da eliminare prima del riconoscimento.
- La lettura libera da sola non basta per abbinare: lo fa il confronto con l'elenco chiuso dei valori della tabella, combinando i tre campi, con una penalità fissa per il campo che non corrisponde, senza un candidato «altro» nella normalizzazione (premierebbe chi non corrisponde a nulla).
- Le vocali accentate della tabella (Ò) sono spesso scritte con l'apostrofo (O'): si valutano entrambe le forme.
- I campi si ritagliano da una pagina a 300 dpi; a 200 dpi la lettura peggiora.
- Il costo è dominato dal confronto con l'elenco: le proiezioni dell'immagine nell'attenzione incrociata si calcolano una volta per campo.
- La soglia di scarto per l'abbinamento automatico va verificata su altre scansioni, in particolare con studenti assenti dalla tabella.

## Esecuzione

Progetto uv separato, con il proprio lockfile e PyTorch per CPU. Dalla cartella `experiments/ocr`:

```sh
uv sync
uv run python mnist_strips.py microsoft/trocr-base-handwritten 60 --digits
uv run python sheet_fields.py scansione.pdf ritagli/
uv run python read_sheets.py scansione.pdf studenti.json risultati/ --truth riferimento.json
```
