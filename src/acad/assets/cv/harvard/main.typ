// Harvard Medical School CV. Layout only: every rule (filters, order, citation format, dates)
// lives in Python (acad/outputs/harvard.py), which writes the JSON read here.
// Build with `uv run acad build cv harvard`.

#let data = json(sys.inputs.at("data", default: "/build/cv/harvard-data.json"))
#let md(s) = eval(s, mode: "markup")

#let body-font = "TeX Gyre Heros"
#let title-font = "TeX Gyre Termes"

#set document(title: "Curriculum Vitae", author: data.meta.at("author", default: ""))
#set page(
  paper: "us-letter",
  margin: (top: 1in, bottom: 1in, left: 0.8in, right: 0.8in),
  footer: context align(center, text(size: 9pt, counter(page).display())),
)
#set text(font: body-font, size: 11pt, lang: "en")
#set par(leading: 0.65em, spacing: 0.9em)

#let link-color = rgb(0%, 10%, 45%)
#show link: set text(fill: link-color)

// Vertical rhythm: the higher the heading level, the more space around it.
// Section titles: all caps in the title font. Try size, tracking (letter spacing), weight,
// or smallcaps(it.body) instead of upper(it.body).
#show heading.where(level: 1): it => block(above: 2.3em, below: 1.25em, sticky: true,
  text(font: title-font, size: 13pt, weight: "regular", tracking: 0.02em, upper(it.body)))
#show heading.where(level: 2): it => block(above: 1.8em, below: 1em, sticky: true,
  text(size: 11pt, weight: "bold", it.body))
#show heading.where(level: 3): it => block(above: 1.6em, below: 1em, sticky: true,
  text(size: 11pt, weight: "regular", underline(it.body)))
#show heading.where(level: 4): it => block(above: 1.5em, below: 0.95em, sticky: true,
  text(size: 11pt, weight: "regular", style: "italic", it.body))

// Column widths per table layout (names are set in Python).
#let layouts = (
  education: (2.4cm, 1.3cm, 1fr, 5.7cm),
  position: (2.4cm, 3.2cm, 1fr, 5.7cm),
  service: (2.4cm, 1fr, 7cm),
  editorial: (2.4cm, 1fr, 9cm),
  honors: (1.5cm, 4.7cm, 5.9cm, 1fr),
  course: (2.4cm, 7.6cm, 1fr),
  innovation: (4.5cm, 1fr),
  two: (2.4cm, 1fr),
)

#let render-table(b) = grid(
  columns: layouts.at(b.layout),
  column-gutter: 0.8em,
  row-gutter: 0.95em,
  ..b.rows.flatten().map(md),
)

#let render-citation(item) = {
  md(item.text)
  if item.link != none { linebreak(); link(item.link) }
  if item.children.len() > 0 {
    v(0.3em)
    list(indent: 0.6em, spacing: 0.9em, ..item.children.map(c => {
      md(c.text)
      if c.link != none { linebreak(); link(c.link) }
    }))
  }
}

#let render-block(b) = {
  if b.type == "heading" {
    heading(level: b.level, outlined: b.level <= 2, md(b.text))
  } else if b.type == "table" {
    render-table(b)
  } else if b.type == "list" {
    pad(left: 0.35in, stack(spacing: 1.3em, ..b.items.map(md)))
  } else if b.type == "citations" {
    set par(justify: true)
    enum(spacing: 1.45em, ..b.items.map(render-citation))
  } else if b.type == "text" {
    if b.size == "small" { block(below: 1.2em, text(size: 10pt, md(b.text))) } else { md(b.text) }
  }
}

// -- Title and header ------------------------------------------------------------------------
#align(center, text(size: 13pt, weight: "bold")[Curriculum Vitae])
#v(0.6cm)

#let meta = data.meta
#let present(v) = v != none and v != "" and v != ()
#let header = (
  ("Date Prepared:", meta.date_prepared),
  ("Name:", md(meta.name)),
  ("Office Address:", if present(meta.office_address) {
    meta.office_address.map(md).join(linebreak()) }),
  ("Work Phone:", if present(meta.work_phone) { md(meta.work_phone) }),
  ("Work Email:", if present(meta.work_email) { md(meta.work_email) }),
  ("Home Page:", if present(meta.homepage) { link(meta.homepage) }),
).filter(r => r.at(1) != none)
#grid(
  columns: (4.1cm, 1fr),
  column-gutter: 0.8em,
  row-gutter: 0.95em,
  ..header.map(r => (strong(r.at(0)), r.at(1))).flatten(),
)

// -- Sections --------------------------------------------------------------------------------
#for section in data.sections {
  heading(level: 1, section.title)
  for b in section.blocks { render-block(b) }
  if section.extra != none {
    set par(justify: section.key == "narrative", spacing: 0.9em)
    eval(read(section.extra), mode: "markup",
      scope: (numbers: data.numbers, facts: data.facts))
  }
}
