// Foglio A4 del link pubblico alle risposte giuste: codice QR grande e indirizzo, da proiettare
// o affiggere, e più in piccolo l'elenco codice compito → risposte giuste. Una sola pagina.
// I dati e le dimensioni sono calcolati da gradient/answers_sheet.py. Soltanto testo nero.
#let data = json("data.json")
#set page(paper: "a4", margin: 10mm)
#set text(lang: "it", size: 11pt, fill: black)
#set align(center)

#text(size: 12pt, data.heading) \
#text(size: 20pt, weight: "bold", data.title)#if data.date != "" [#h(0.6em)#text(size: 14pt, data.date)]

#v(1mm)
#let side = data.qr_side * 1mm
#let unit = side / data.modules
#box(width: side, height: side, {
  for (row, column, length) in data.runs {
    // Un po' più alti del modulo: niente righe bianche fra righe adiacenti nei visualizzatori.
    place(dx: column * unit, dy: row * unit, rect(width: length * unit, height: unit + 0.05mm, fill: black, stroke: none))
  }
})

#text(font: "DejaVu Sans Mono", size: data.url_size * 1pt, weight: "bold", data.url) \
#text(size: 10pt)[Inquadrare il codice QR o aprire l'indirizzo, poi inserire il codice compito stampato sul foglio.]

#if data.columns > 0 {
  v(2mm)
  line(length: 100%, stroke: 0.5pt + black)
  v(-1mm)
  text(size: 9pt)[Risposte giuste per codice compito]
  v(-1mm)
  set text(font: "DejaVu Sans Mono", size: data.list_size * 1pt)
  set align(left)
  grid(
    columns: (data.column_width * 1mm,) * data.columns,
    // Colonne giustificate: lo spazio fra le colonne, almeno 3 mm come GUTTER, si allarga fino al margine destro.
    column-gutter: 1fr,
    rows: data.list_size * 1.15pt,
    // Niente a capo nelle voci: la larghezza delle colonne è calcolata per la voce più lunga.
    ..data.cells.map(((code, groups)) => if code == "" [] else { box[*#code* #groups.join(h(0.35em))] }),
  )
}
