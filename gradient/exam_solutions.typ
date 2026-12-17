// Modello di stampa delle soluzioni del compito, o del testo degli esercizi: A4, tutti gli
// esercizi nell'ordine del compito, con tutte le varianti e le risposte nello stesso ordine. Con le
// soluzioni la risposta giusta è segnata e gli esercizi aperti hanno la soluzione, se c'è; nel testo
// degli esercizi né l'una né l'altra.
// Niente codici né dati degli studenti: è materiale da distribuire.
// I dati arrivano da data.json; i testi Typst del docente sono file separati inclusi per nome.
#let data = json("data.json")
// Cartella dei testi del docente: vuota nella compilazione di Gradient, quella del sorgente scaricato nello ZIP.
#let dir = data.at("dir", default: "")
// Tutte le scritte sono nere: le stampanti retinano il grigio e il testo piccolo diventa illeggibile.
#let letters = "ABCDEFGHIJ".clusters()

#set document(title: data.title)
#set text(lang: "it", size: 10.5pt)
#set par(justify: true, leading: 0.6em, spacing: 0.9em)
#set page(paper: "a4", margin: (x: 18mm, top: 16mm, bottom: 16mm),
  footer: context align(right, text(size: 8pt)[#data.title · pagina #counter(page).display()]))

// Lettera della risposta: cerchiata, e annerita se è la risposta giusta.
#let radius = 2mm
#let letter(label, filled) = box(baseline: 1.3mm,
  circle(radius: radius, stroke: 0.5pt, fill: if filled { black } else { none }, inset: 0pt,
    align(center + horizon, text(size: 6.5pt, weight: "bold", fill: if filled { white } else { black }, label))))

#text(size: 9pt, (data.course, data.date).filter(part => part != "").join(" · "))
#linebreak()
#text(size: 15pt, weight: "bold", data.title)
#linebreak()
#text(size: 11pt, if data.practice [Testo esercizi] else [Soluzioni])
#if data.points != none {
  let (correct, wrong, blank) = data.points
  // «1 punto» al singolare, anche negativo; altrimenti «punti» (per esempio 0,5 punti).
  let points(value) = [#value #if value in ("1", "\u{2212}1") [punto] else [punti]]
  v(1mm)
  text(size: 9pt)[Risposta multipla: giusta #points(correct), sbagliata #points(wrong), vuota #points(blank).]
}
#v(2mm)
#line(length: 100%, stroke: 0.5pt)

#for (number, exercise) in data.exercises.enumerate(start: 1) {
  v(4mm)
  block(sticky: true, {
    text(size: 12pt, weight: "bold")[Esercizio #number]
    if exercise.points != "" { text(size: 10.5pt)[ #h(1mm) (#exercise.points)] }
  })
  for (index, variant) in exercise.variants.enumerate(start: 1) {
    if exercise.variants.len() > 1 {
      v(2mm)
      block(sticky: true, text(weight: "bold", style: "italic")[Variante #index])
    }
    include dir + variant.text + ".typ"
    if variant.options.len() > 0 {
      v(1mm)
      // Altezza delle righe sull'ingombro reale: le frazioni in linea non si sovrappongono.
      set text(top-edge: "bounds", bottom-edge: "bounds")
      grid(columns: (auto, 1fr), column-gutter: 2mm, row-gutter: 1.2mm, align: (left + horizon, left + horizon),
        ..variant.options.enumerate().map(((position, file)) => (
          letter(letters.at(position), position == variant.correct), include dir + file + ".typ",
        )).flatten())
    }
    if variant.solution != none {
      v(1mm)
      block(width: 100%, stroke: (left: 1pt), inset: (left: 3mm, y: 1mm), {
        text(weight: "bold")[Soluzione]
        v(0.5mm)
        include dir + variant.solution + ".typ"
      })
    }
  }
  if number < data.exercises.len() {
    v(2mm)
    line(length: 100%, stroke: 0.4pt)
  }
}

// Riepilogo richiesto dalla compilazione dei compiti; qui non c'è nulla da controllare.
#metadata(())<summary>
