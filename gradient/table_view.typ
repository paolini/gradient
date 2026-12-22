// Stampa di una vista di una tabella: titolo e griglia, con l'intestazione ripetuta su ogni pagina.
// I dati arrivano da data.json, già formattati come nella griglia; nessun testo è interpretato come Typst.
#let data = json("data.json")

#set document(title: data.title)
#set text(lang: "it", size: 10pt)
#set par(leading: 0.45em)

#let margin = 12mm
// Celle più larghe di così vanno a capo: un testo lungo non decide da solo il corpo dell'intera tabella.
#let widest = 60mm
#let aligns = (left: left, right: right, center: center)

#let cell(value, column) = if column.mono { raw(value) } else { value }

// natural: colonne larghe quanto il contenuto, per misurare; altrimenti la tabella sta nella pagina andando a capo.
#let grid-of(size, natural: false) = {
  set text(size: size, number-width: "tabular")
  show raw: set text(size: size * 0.9)
  let fit(body) = if natural { context { let width = measure(body).width; box(width: calc.min(width, widest), body) } } else { body }
  table(
    columns: data.columns.len(),
    align: (x, y) => aligns.at(data.columns.at(x).align) + horizon,
    stroke: 0.4pt,
    inset: (x: 0.4em, y: 0.35em),
    table.header(..data.header.flatten().map(item => table.cell(
      colspan: item.colspan, rowspan: item.rowspan,
      align: if item.colspan > 1 { center + horizon } else { auto },
      fit(strong(item.text))))),
    ..data.rows.map(row => row.enumerate().map(((index, item)) => table.cell(
      fill: if item.color == none { none } else { rgb(item.color) },
      fit(cell(item.text, data.columns.at(index)))))).flatten(),
  )
}

// Con orientamento automatico si preferisce il verticale finché il testo resta leggibile, poi l'orizzontale.
#let candidates = {
  if data.orientation != "landscape" { (10pt, 9pt, 8pt).map(size => (false, size)) }
  if data.orientation == "portrait" { (7pt, 6pt).map(size => (false, size)) }
  if data.orientation != "portrait" { (10pt, 9pt, 8pt, 7pt, 6pt).map(size => (true, size)) }
}

#context {
  // La larghezza è proporzionale al corpo, salvo il limite delle celle: basta misurare finché una misura entra.
  let choice = candidates.find(((flipped, size)) => {
    let available = if flipped { 297mm } else { 210mm }
    measure(grid-of(size, natural: true)).width <= available - 2 * margin
  })
  let (flipped, size) = if choice == none { candidates.last() } else { choice }
  set page(paper: "a4", flipped: flipped, margin: margin,
    footer: context align(right, text(size: 8pt)[#data.title · pagina #counter(page).get().first() di #counter(page).final().first()]))
  if data.heading != "" { block(below: 2mm, text(size: 9pt, data.heading)) }
  block(below: 2mm, text(size: 15pt, weight: "bold", data.title))
  if data.details != "" { block(text(size: 9pt, data.details)) }
  v(2mm)
  grid-of(size)
}
