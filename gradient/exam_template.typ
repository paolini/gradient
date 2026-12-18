// Modello di stampa dei compiti: un foglio A4, solo fronte, per ogni codice.
// I dati arrivano da data.json; i testi Typst del docente sono file separati inclusi per nome,
// mentre nomi e matricole sono stringhe e quindi stampati come testo, senza interpretarli.
#let data = json("data.json")
// Cartella dei testi del docente: vuota nella compilazione di Gradient, quella del sorgente scaricato nello ZIP.
#let dir = data.at("dir", default: "")
// Tutte le scritte sono nere: le stampanti retinano il grigio e il testo piccolo diventa illeggibile.
// Fa eccezione il foglio di consultazione di un elaborato (sheet.review), pensato per lo schermo.
#let letters = "ABCDEFGHIJ".clusters()
#let right-color = rgb("#1b7f3b")
#let wrong-color = rgb("#c62828")
#let unsure-color = rgb("#b26a00")
// Simbolo e colore dello stato di una domanda nella consultazione.
#let outcome = (
  right: ("✓", right-color), wrong: ("✗", wrong-color), blank: ("–", black), unsure: ("?", unsure-color),
)
// Aspetto di una risposta nella consultazione: la data è piena (verde se giusta, rossa se sbagliata),
// la giusta non data ha il bordo verde spesso.
#let mark-style(mark, position) = {
  if mark == none { return (filled: false, color: black, ring: false) }
  let given = mark.given == position
  let correct = mark.correct == position
  (filled: given, color: if given and not correct { wrong-color } else if correct { right-color } else { black },
   ring: correct and not given)
}

#set document(title: data.title)
#set text(lang: "it", size: 9.5pt)
#set par(justify: true, leading: 0.55em, spacing: 0.8em)
#set page(
  paper: "a4",
  margin: (x: 13mm, top: 13mm, bottom: 12mm),
  // Segni di registrazione per la lettura ottica, agli angoli di ogni foglio.
  background: {
    let mark = square(size: 4mm, fill: black)
    // A 7 mm dai bordi: fuori dal margine non stampabile e dalla zona che gli scanner tagliano.
    // I centri sono anche in gradient/omr.py (MARKS_MM).
    place(top + left, dx: 7mm, dy: 7mm, mark)
    place(top + right, dx: -7mm, dy: 7mm, mark)
    place(bottom + left, dx: 7mm, dy: -7mm, mark)
    place(bottom + right, dx: -7mm, dy: -7mm, mark)
  },
)

// Raggio delle caselle; con tag la casella registra il proprio centro (in mm dall'angolo
// in alto a sinistra della pagina) per la lettura ottica.
#let radius = 1.9mm
#let bubble(label, filled: false, tag: none, color: black, ring: false) = box(baseline: 1.2mm, {
  circle(radius: radius, stroke: if ring { 1.2pt + color } else { 0.5pt + color }, fill: if filled { color } else { none }, inset: 0pt,
    align(center + horizon, text(size: 6pt, fill: if filled { white } else { black }, label)))
  if tag != none {
    place(top + left, context {
      let position = here().position()
      [#metadata((..tag, x: (position.x + radius) / 1mm, y: (position.y + radius) / 1mm))<bubble>]
    })
  }
})

#let field(label, value) = {
  text(size: 7.5pt, label)
  v(1mm, weak: true)
  box(width: 100%, height: 5.5mm, stroke: (bottom: 0.5pt), inset: (bottom: 1mm),
    align(bottom, text(size: 11pt, value)))
}

// Codice in caselle già annerite: una colonna per cifra, dall'alto 0…9.
#let code-grid(code, digits) = {
  let value = str(code)
  let value = "0" * (digits - value.len()) + value
  grid(columns: digits, column-gutter: 0.8mm, row-gutter: 0.6mm, align: center + horizon,
    ..range(10).map(n => value.clusters().enumerate().map(((column, digit)) => bubble(str(n), filled: str(n) == digit,
      tag: (code: code, kind: "code", digit: column, value: n)))).flatten())
}

// Griglia delle risposte: una colonna per domanda e una riga per lettera, così l'altezza
// dipende soltanto dal numero massimo di risposte. Oltre per-row domande si va a capo.
// marks: segni della consultazione, uno per domanda, oppure vuoto.
#let answer-grid(code, items, per-row: 30, marks: ()) = {
  let mark(index) = if index < marks.len() { marks.at(index) } else { none }
  let rows = calc.max(..items.map(item => item.options.len()))
  let blocks = range(0, items.len(), step: per-row).map(start => {
    let indices = range(start, calc.min(start + per-row, items.len()))
    grid(columns: indices.len(), column-gutter: 0.8mm, row-gutter: 0.6mm, align: center + horizon,
      ..indices.map(index => text(size: 7.5pt, weight: "bold", str(index + 1))),
      ..range(rows).map(row => indices.map(index =>
        if row < items.at(index).options.len() {
          bubble(letters.at(row), tag: (code: code, kind: "answer", question: index, option: row), ..mark-style(mark(index), row))
        } else { [] })).flatten(),
      ..if marks.len() > 0 { indices.map(index => {
        let (symbol, color) = if mark(index) == none { ("", black) } else { outcome.at(mark(index).status) }
        text(size: 8pt, weight: "bold", fill: color, symbol)
      }) } else { () })
  })
  stack(spacing: 3mm, ..blocks)
}

#for (number, sheet) in data.sheets.enumerate() {
  if number > 0 { pagebreak() }
  let review = sheet.at("review", default: none)
  let marks = if review == none { () } else { review.marks }
  let mark(index) = if index < marks.len() { marks.at(index) } else { none }
  [#metadata(sheet.code)<sheet-start>]
  grid(columns: (1fr, auto), column-gutter: 6mm, align: (left + top, center + top),
    {
      text(size: 8.5pt, (data.course, data.date).filter(part => part != "").join(" · "))
      linebreak()
      text(size: 13pt, weight: "bold", data.title)
      v(2.5mm)
      grid(columns: (1fr, 1fr, 30mm), column-gutter: 4mm,
        field("Cognome", sheet.last_name), field("Nome", sheet.first_name), field("Matricola", sheet.matricola))
      v(3mm)
      {
        let (correct, wrong, blank) = data.points
        let parts = ()
        if data.duration > 0 { parts.push([Tempo a disposizione: *#data.duration minuti*]) }
        // «1 punto» al singolare, anche negativo; altrimenti «punti» (per esempio 0,5 punti).
        let points(value) = [*#value #if value in ("1", "\u{2212}1") [punto] else [punti]*]
        parts.push([Risposta giusta #points(correct), sbagliata #points(wrong), vuota #points(blank)])
        text(size: 9pt, parts.join([ #h(1mm)·#h(1mm) ]))
      }
      v(2mm)
      block(width: 100%, stroke: 0.5pt + black, radius: 2mm, inset: 3mm, layout(size => {
        let instructions = if review != none { text(size: 9pt, review.summary) } else { text(size: 7.5pt)[Annerire con cura il cerchio con la risposta giusta o lasciare in bianco per non rispondere.  
          #if data.complement [ Per modificare una singola risposta annerire tutti i cerchi tranne quello giusto, annerendo tutti i cerchi la risposta è considerata vuota.]] }
        // Istruzioni sempre accanto alla griglia, in almeno 40 mm: se le domande non ci stanno
        // in una riga, la griglia va a capo in righe di lunghezza bilanciata.
        let gap = 5mm
        let fit = calc.max(1, calc.floor((size.width - gap - 40mm + 0.8mm) / (2 * radius + 0.8mm)))
        let rows = calc.ceil(sheet.items.len() / fit)
        let answers = answer-grid(sheet.code, sheet.items, per-row: calc.max(1, calc.ceil(sheet.items.len() / calc.max(1, rows))), marks: marks)
        grid(columns: (auto, 1fr), column-gutter: gap, align: (left + top, left + horizon), answers, instructions)
      }))
    },
    {
      box(stroke: 0.8pt, inset: (x: 3mm, y: 2mm), align(center)[
        #text(size: 7pt)[Codice] \
        #text(size: 16pt, weight: "bold", str(sheet.code))
      ])
      v(1.5mm)
      text(size: 6.5pt)[non modificare]
      v(1mm, weak: true)
      code-grid(sheet.code, data.digits)
    },
  )
  if data.header {
    v(2.5mm)
    include dir + "header.typ"
  }
  v(3mm)
  columns(2, gutter: 6mm, for (index, item) in sheet.items.enumerate() {
    let number = text(weight: "bold", str(index + 1) + ".")
    if mark(index) != none {
      let (symbol, color) = outcome.at(mark(index).status)
      number = [#number#h(0.6mm)#text(weight: "bold", fill: color, symbol)]
    }
    let body = grid(columns: (auto, 1fr), column-gutter: 1.5mm,
      number,
      {
        include dir + item.text + ".typ"
        v(1mm)
        // Altezza delle righe sull'ingombro reale: le frazioni in linea non si sovrappongono.
        set text(top-edge: "bounds", bottom-edge: "bounds")
        grid(columns: (auto, 1fr), column-gutter: 1.2mm, row-gutter: 1mm, align: (left + horizon, left + horizon),
          ..item.options.enumerate().map(((position, file)) => (
            if mark(index) == none { text(weight: "bold", letters.at(position) + ")") }
            else { bubble(letters.at(position), ..mark-style(mark(index), position)) },
            include dir + file + ".typ",
          )).flatten())
      },
    )
    // Un esercizio resta intero se sta nella colonna; se è più alto si divide, e il
    // conteggio delle pagine segnala lo sforamento invece di tagliarlo fuori dal foglio.
    layout(size => {
      let height = measure(body, width: size.width).height
      // Riga di separazione sul bordo superiore: resta sempre attaccata all'esercizio che segue.
      let separated = index > 0
      block(breakable: height > size.height, below: 3mm, width: 100%,
        stroke: if separated { (top: 0.4pt + black) } else { none },
        inset: (top: if separated { 2.5mm } else { 0mm }), body)
    })
  })
  [#metadata(sheet.code)<sheet-end>]
}

// Riepilogo letto dal backend: pagine occupate da ogni codice.
#context [#metadata(query(<sheet-start>).zip(query(<sheet-end>)).map(((start, end)) => (
  code: start.value, pages: end.location().page() - start.location().page() + 1,
)))<summary>]
