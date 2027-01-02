// Modelli di stampa dei compiti a esercizi aperti, scelti da data.template:
// - "a3", due esercizi su un A3 fronte-retro piegato a libretto. Pagina 1: intestazione, poi spazio per
//   l'esercizio 2; pagina 2: esercizio 1, che prosegue nella 3; pagina 4: esercizio 2, che prosegue nella 1;
// - "a3-three", tre esercizi sullo stesso libretto. Pagina 1: intestazione e spazio per continuare;
//   pagine 2, 3 e 4: un esercizio ciascuna;
// - "a4-open", due esercizi su un A4 fronte-retro. Fronte: intestazione ed esercizio 1; retro: esercizio 2;
// - "a4-two-parts", quattro esercizi in due parti consegnate separatamente, un A4 fronte-retro ciascuna con
//   l'intestazione completa: esercizi 1 e 2 nella prima, 3 e 4 nella seconda. Escono prima tutti i fogli
//   della prima parte e poi tutti quelli della seconda, già divisi in due pacchi;
// - "a3-two-parts", come sopra ma ogni parte è un libretto A3 disposto come in "a3": esercizi 1 e 2 nel
//   primo (pagine 1-4), 3 e 4 nel secondo (pagine 5-8);
// - "a4-list", quante domande si vuole una di seguito all'altra, senza spazio per le risposte, su un A4 che
//   continua sul retro se serve; oltre le due facciate il foglio è segnalato nel riepilogo.
// Per i libretti, con paper "a3" i fogli sono già imposti (fronte 4|1, retro 2|3, da stampare fronte-retro sul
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

// Intestazione della pagina 1, seguita dal contenuto indicato; part è il nome della parte, se il compito è diviso.
#let cover(sheet, body, part: none) = {
  // Un riquadro e non una riga sotto, che si confonderebbe con quelle dei dati da compilare.
  block(width: 100%, stroke: 0.5pt, radius: 2mm, inset: 4mm, below: 4mm, {
    grid(columns: (1fr, auto), column-gutter: 6mm, align: (left + top, right + top),
      {
        text(size: 8.5pt, (data.course, data.date).filter(part => part != "").join(" · "))
        linebreak()
        text(size: 14pt, weight: "bold", if part != none [#data.title — #part] else { data.title })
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
      text(size: 9.5pt)[Tempo a disposizione#if part != none [ per questa parte]: *#data.duration minuti*]
    }
    if data.header {
      v(3mm)
      include dir + "header.typ"
    }
  })
  body
}

#let parts = ("Prima parte", "Seconda parte")
// Pagine logiche di ciascuna parte, per i modelli in due parti; none per gli altri.
#let part-pages = ("a4-two-parts": 2, "a3-two-parts": 4).at(data.template, default: none)

// Le quattro pagine di un libretto con due esercizi, numerati da first; le pagine da first-page.
#let booklet(sheet, items, first: 1, first-page: 1, part: none) = (
  cover(sheet, note[Continua svolgimento dell'esercizio #(first + 1), che inizia a pagina #(first-page + 3).], part: part),
  exercise(first, items.at(0)),
  note[Continua svolgimento dell'esercizio #first.],
  exercise(first + 1, items.at(1)),
)

// Pagine logiche A4 di un compito, in ordine.
#let bodies(sheet) = {
  let items = sheet.items
  if data.template == "a4-open" {
    (cover(sheet, v(2mm) + exercise(1, items.at(0))), exercise(2, items.at(1)))
  } else if data.template == "a4-two-parts" {
    parts.enumerate().map(((index, part)) => (
      cover(sheet, v(2mm) + exercise(2 * index + 1, items.at(2 * index)), part: part),
      exercise(2 * index + 2, items.at(2 * index + 1)),
    )).flatten()
  } else if data.template == "a3-two-parts" {
    parts.enumerate().map(((index, part)) => booklet(sheet, items.slice(2 * index, 2 * index + 2),
      first: 2 * index + 1, first-page: 4 * index + 1, part: part)).flatten()
  } else if data.template == "a3-three" {
    (cover(sheet, note[Spazio per continuare gli svolgimenti: indicare il numero dell'esercizio.]),
      ..items.enumerate(start: 1).map(((number, item)) => exercise(number, item)))
  } else {
    booklet(sheet, items)
  }
}

// Una pagina logica A4: il contenuto è ritagliato alla pagina e, se non ci sta, la pagina
// viene segnalata nel riepilogo invece di sconfinare nella pagina accanto.
#let logical(sheet, number, body) = {
  let part = if part-pages != none { parts.at(calc.quo(number - 1, part-pages)) }
  let footer = text(size: 7.5pt,
    (if sheet.code != none { "Codice " + str(sheet.code) } else { none }, part, "pagina " + str(number)).filter(part => part != none).join(" · "))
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

// Facciate occupate da ogni foglio dell'elenco (richiede context). Si ricavano dai segnaposto dentro i
// blocchi del testo e non dalla posizione di chi le legge, che l'interruzione di pagina sposterebbe.
#let list-lengths() = query(<list-start>).zip(query(<list-end>)).map(((start, end)) => end.location().page() - start.location().page() + 1)

// Elenco di domande: a differenza delle pagine logiche il testo scorre da una facciata all'altra.
#let list-sheet(position, sheet) = page(margin: margin, footer: context {
  let number = here().page() - query(<list-start>).at(position).location().page() + 1
  align(right, text(size: 7.5pt,
    (if sheet.code != none { "Codice " + str(sheet.code) } else { none }, "pagina " + str(number)).filter(part => part != none).join(" · ")))
}, {
  block(width: 100%, [#metadata(none)<list-start>] + cover(sheet, none))
  for (index, item) in sheet.items.enumerate(start: 1) {
    let body = exercise(index, item)
    let end = if index == sheet.items.len() [#metadata(none)<list-end>]
    // Una domanda si divide tra le facciate soltanto se è più alta di una facciata.
    context block(width: 100%, above: 6mm, below: 0mm, breakable: measure(block(width: inner-width, body)).height > inner-height, body + end)
  }
  // Se almeno un foglio usa il retro, gli altri hanno il retro vuoto: la stampa fronte-retro resta allineata.
  context {
    let lengths = list-lengths()
    if lengths.at(position, default: 0) == 1 and lengths.any(length => length > 1) { pagebreak(); box() }
  }
})

// Facciate di stampa di un gruppo di pagine logiche: un libretto A3 imposto oppure le pagine A4 in ordine.
#let faces(pages) = if data.paper == "a3" {
  // Retro capovolto, per le stampanti che ignorano il lato di rilegatura del fronte-retro.
  let back = grid(columns: 2, pages.at(1), pages.at(2))
  // Fronte: 4 a sinistra e 1 a destra; retro: 2 a sinistra e 3 a destra.
  (grid(columns: 2, pages.at(3), pages.at(0)), if data.flip_back { rotate(180deg, back) } else { back })
} else { pages }

#if data.template == "a4-list" {
  for (index, sheet) in data.sheets.enumerate() { list-sheet(index, sheet) }
} else {
  let sheets = data.sheets.map(sheet => bodies(sheet).enumerate(start: 1).map(((number, body)) => logical(sheet, number, body)))
  // Due parti: prima il foglio della prima parte di ogni codice, poi quello della seconda.
  let groups = if part-pages != none {
    sheets.map(pages => pages.slice(0, part-pages)) + sheets.map(pages => pages.slice(part-pages))
  } else { sheets }
  groups.map(faces).flatten().join(pagebreak())
}

// Riepilogo letto dal backend: pagine il cui contenuto non sta nella pagina.
#context {
  let long = if data.template == "a4-list" {
    list-lengths().enumerate().filter(((_, length)) => length > 2).map(((index, _)) => (code: data.sheets.at(index).code, page: 3))
  } else { () }
  [#metadata(query(<overflow>).map(entry => entry.value) + long)<summary>]
}
