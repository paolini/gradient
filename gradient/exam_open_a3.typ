// Modello di stampa dei compiti con due esercizi aperti: un A3 fronte-retro piegato a libretto.
// Pagina 1: intestazione, poi spazio per l'esercizio 2; pagina 2: esercizio 1, che prosegue
// nella 3; pagina 4: esercizio 2, che prosegue nella 1.
// Con paper "a3" i fogli sono già imposti (fronte 4|1, retro 2|3, da stampare fronte-retro sul
// lato corto); con "a4" le quattro pagine escono in ordine, per l'impaginazione della stampante.
// I dati arrivano da data.json; i testi Typst del docente sono file separati inclusi per nome,
// mentre nomi e matricole sono stringhe e quindi stampati come testo, senza interpretarli.
#let data = json("data.json")
// Cartella dei testi del docente: vuota nella compilazione di Gradient, quella del sorgente scaricato nello ZIP.
#let dir = data.at("dir", default: "")
// Tutte le scritte sono nere: le stampanti retinano il grigio e il testo piccolo diventa illeggibile.
#let page-width = 210mm
#let page-height = 297mm
#let margin = (x: 16mm, top: 15mm, bottom: 14mm)
#let inner-width = page-width - 2 * margin.x
#let inner-height = page-height - margin.top - margin.bottom - 6mm

#set document(title: data.title)
#set text(lang: "it", size: 10.5pt)
#set par(justify: true, leading: 0.6em, spacing: 0.9em)
#set page(..if data.paper == "a3" { (paper: "a3", flipped: true) } else { (paper: "a4") }, margin: 0mm)

#let field(label, value) = {
  text(size: 7.5pt, label)
  v(1mm, weak: true)
  box(width: 100%, height: 6mm, stroke: (bottom: 0.5pt), inset: (bottom: 1mm),
    align(bottom, text(size: 11pt, value)))
}

#let note(body) = text(size: 8pt, style: "italic", body)

#let exercise(number, item) = {
  text(size: 12pt, weight: "bold")[Esercizio #number]
  if item.points != "" { text(size: 10.5pt)[ #h(1mm) (#item.points)] }
  v(2mm)
  include dir + item.text + ".typ"
}

#let cover(sheet) = {
  grid(columns: (1fr, auto), column-gutter: 6mm, align: (left + top, right + top),
    {
      text(size: 8.5pt, (data.course, data.date).filter(part => part != "").join(" · "))
      linebreak()
      text(size: 14pt, weight: "bold", data.title)
    },
    if sheet.code != none {
      box(stroke: 0.8pt, inset: (x: 3mm, y: 2mm), align(center)[
        #text(size: 7pt)[Codice] \
        #text(size: 16pt, weight: "bold", str(sheet.code))
      ])
    },
  )
  v(3mm)
  grid(columns: (1fr, 1fr, 32mm), column-gutter: 4mm,
    field("Cognome", sheet.last_name), field("Nome", sheet.first_name), field("Matricola", sheet.matricola))
  if data.duration > 0 {
    v(3mm)
    text(size: 9.5pt)[Tempo a disposizione: *#data.duration minuti*]
  }
  if data.header {
    v(3mm)
    include dir + "header.typ"
  }
  v(3mm)
  line(length: 100%, stroke: 0.4pt)
  v(1mm)
  note[Continua lo svolgimento dell'esercizio 2, che inizia a pagina 4.]
}

// Una pagina logica A4: il contenuto è ritagliato alla pagina e, se non ci sta, la pagina
// viene segnalata nel riepilogo invece di sconfinare nella pagina accanto.
#let logical(sheet, number, body) = {
  let footer = text(size: 7.5pt,
    (if sheet.code != none { "Codice " + str(sheet.code) } else { none }, "pagina " + str(number)).filter(part => part != none).join(" · "))
  box(width: page-width, height: page-height, clip: true, inset: (x: margin.x, top: margin.top, bottom: margin.bottom), {
    context {
      if measure(block(width: inner-width, body)).height > inner-height {
        [#metadata((code: sheet.code, page: number))<overflow>]
      }
    }
    block(width: 100%, height: inner-height, body)
    align(right, footer)
  })
}

#for (index, sheet) in data.sheets.enumerate() {
  let (first, second) = sheet.items
  let pages = (
    logical(sheet, 1, cover(sheet)),
    logical(sheet, 2, exercise(1, first)),
    logical(sheet, 3, note[Svolgimento dell'esercizio 1.]),
    logical(sheet, 4, exercise(2, second)),
  )
  if index > 0 { pagebreak() }
  if data.paper == "a3" {
    // Fronte: 4 a sinistra e 1 a destra; retro: 2 a sinistra e 3 a destra.
    grid(columns: 2, pages.at(3), pages.at(0))
    pagebreak()
    // Retro capovolto, per le stampanti che ignorano il lato di rilegatura del fronte-retro.
    let back = grid(columns: 2, pages.at(1), pages.at(2))
    if data.flip_back { rotate(180deg, back) } else { back }
  } else {
    pages.join(pagebreak())
  }
}

// Riepilogo letto dal backend: pagine il cui contenuto non sta nella pagina.
#context [#metadata(query(<overflow>).map(entry => entry.value))<summary>]
