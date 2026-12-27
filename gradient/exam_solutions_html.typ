// Testo degli esercizi, o soluzioni, da leggere nel browser: stessi dati ed esercizi, varianti e
// risposte nello stesso ordine di exam_solutions.typ, che produce il PDF di riferimento.
// Titolo, corso e data sono nella barra della pagina (Portal.tsx); lo stile è in typst_render.py.
#let data = json("data.json")
// Testi che l'esportazione HTML non sa rendere per intero: si disegnano come immagini, uguali al PDF.
#let framed = json("framed.json")
#let letters = "ABCDEFGHIJ".clusters()
#let width = 16cm

#set document(title: data.title)
#set text(lang: "it", size: 11pt)

#let el(tag, class, body) = html.elem(tag, attrs: (class: class), body)

// L'esportazione numera sempre 1, 2, 3: si scrive il numero scelto nel testo, per esempio a).
#show enum: it => context {
  if target() != "html" { return it }
  let number = if it.start == auto { 1 } else { it.start }
  el("ol", "numbered", for item in it.children {
    if item.number != auto { number = item.number }
    html.elem("li", {
      el("span", "number", numbering(it.numbering, number))
      html.elem("div", item.body)
    })
    number += 1
  })
}

#let fragment(name) = {
  let body = include name + ".typ"
  if name in framed {
    context {
      let natural = measure(body).width
      // Il margine evita di tagliare ciò che sporge dalla riga, come la gamba della g.
      html.frame(block(width: calc.min(natural, width) + 2pt, inset: (x: 1pt, y: 4pt), body))
    }
  } else { body }
}

#if data.points != none {
  let (correct, wrong, blank) = data.points
  let points(value) = [#value #if value in ("1", "\u{2212}1") [punto] else [punti]]
  el("p", "details")[Risposta multipla: giusta #points(correct), sbagliata #points(wrong), vuota #points(blank).]
}

#for (number, exercise) in data.exercises.enumerate(start: 1) {
  el("section", "exercise", {
    html.elem("h2", {
      [Esercizio #number]
      if exercise.points != "" { html.elem("small")[ (#exercise.points)] }
    })
    for (index, variant) in exercise.variants.enumerate(start: 1) {
      el("div", "variant", {
        if exercise.variants.len() > 1 { html.elem("h3")[Variante #index] }
        el("div", "text", fragment(variant.text))
        if variant.options.len() > 0 {
          el("ul", "options", for (position, file) in variant.options.enumerate() {
            let correct = position == variant.correct
            el("li", if correct { "correct" } else { "option" }, {
              el("span", "letter", letters.at(position))
              html.elem("div", fragment(file))
            })
          })
        }
        if variant.solution != none {
          el("div", "solution", {
            html.elem("h4")[Soluzione]
            html.elem("div", fragment(variant.solution))
          })
        }
      })
    }
  })
}
