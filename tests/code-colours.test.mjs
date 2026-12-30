// template/report.js, code colours: bn.codeTokens(lang, text) lists the coloured pieces of a code block as
// [class, text]. The page's side (the painted ranges) is tested in tests/test_browser.py, CodeColours.
//     node --test tests/
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import vm from 'node:vm'

const SRC = readFileSync(new URL('../template/report.js', import.meta.url), 'utf8')

// A document still loading: report.js defines everything and waits for DOMContentLoaded, which never comes.
const on = { addEventListener() {}, removeEventListener() {} }
const window = { ...on }
vm.runInNewContext(SRC, {
  window, console, setTimeout, clearTimeout, navigator: { platform: '', userAgent: '' }, location: { search: '', hash: '' },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, matchMedia: () => ({ matches: false, ...on }),
  document: { ...on, readyState: 'loading', documentElement: { getAttribute: () => null, setAttribute() {}, hasAttribute: () => false } },
})
const all = (lang, text) => JSON.parse(JSON.stringify(window.bn.codeTokens(lang, text)))
const of = (cls, lang, text) => all(lang, text).filter((t) => t[0] === cls).map((t) => t[1])

test('python: definitions, decorators, comments and numbers', () => {
  assert.deepEqual(all('python', '@app.get\ndef area(r):  # square\n    return 3.14 * r ** 2'), [
    ['name', '@app.get'], ['keyword', 'def'], ['name', 'area'], ['comment', '# square'], ['keyword', 'return'],
    ['number', '3.14'], ['number', '2']])
})

test('python: strings over several lines, prefixes and quotes in strings; a # in a string is no comment', () => {
  const doc = '"""One "word"\n# not a comment\n\'\'\' \\""" end"""'
  assert.deepEqual(all('python', `x = ${doc}\ny = f"#{x['a']} \\" #" + rb'\\'#'`), [
    ['string', doc], ['string', `f"#{x['a']} \\" #"`], ['string', "rb'\\'#'"]])
})

test('python: a string left open ends with its line, and words that only contain a keyword stay plain', () => {
  assert.deepEqual(all('python', "x = 'open\nif y: format(classify, a.import_, für)"), [['string', "'open"], ['keyword', 'if']])
  assert.deepEqual(of('keyword', 'python', 'x.is.not_, is_not, a.is'), [])
})

test("python: quotes inside the braces of an f-string, the string's own included", () => {
  assert.deepEqual(all('python', 'f"{row["#id"]} m" + 1  # c'), [['string', 'f"{row["#id"]} m"'], ['number', '1'], ['comment', '# c']])
  assert.deepEqual(of('string', 'python', "rf'{d['a']:>{w}}', F\"{{\" + \"}}\", f\"{x!r}{y[\"a\"]}\""),
    ["rf'{d['a']:>{w}}'", 'F"{{"', '"}}"', 'f"{x!r}{y["a"]}"'])
  assert.deepEqual(all('python', 'f"{a" + 1\nf"""{b["c"]}\n#""" + 2'),
    [['string', 'f"{a"'], ['number', '1'], ['string', 'f"""{b["c"]}\n#"""'], ['number', '2']])
  assert.deepEqual(of('string', 'python', '"{" + x["a"] + "}"'), ['"{"', '"a"', '"}"']) // no f, no fields
})
test('bash: a # is a comment only at the start of a word', () => {
  assert.deepEqual(of('comment', 'bash', 'echo a#b ${#x} $# http://x.de/#top "# no" # yes\n#also'), ['# yes', '#also'])
})

test('bash: variables, also inside double quotes but not inside single ones', () => {
  assert.deepEqual(all('bash', `cp "$HOME/a b" '$HOME' \${x:-1} \\"`), [
    ['string', '"'], ['ref', '$HOME'], ['string', '/a b"'], ['string', "'$HOME'"], ['ref', '${x:-1}']])
})

test('bash: a keyword counts where a command starts', () => {
  assert.deepEqual(of('keyword', 'bash', 'for f in *.py; do\n  if grep -q in "$f"; then echo wait for it if done; fi\ndone'),
    ['for', 'in', 'do', 'if', 'then', 'fi', 'done'])
  assert.deepEqual(of('name', 'bash', 'deploy() {\n  run\n}\nfunction stop {'), ['deploy', 'stop'])
})

test("bash: a here-document's body is plain, what follows it and the rest of its first line are not", () => {
  assert.deepEqual(all('bash', "cat <<'EOF' > $OUT # note\ndon't $x # plain\nEOF\nexit 3"), [
    ['ref', '$OUT'], ['comment', '# note'], ['keyword', 'exit'], ['number', '3']])
  assert.deepEqual(all('bash', 'cat <<EOF\nif'), [['keyword', 'if']]) // no end: not a here-document
})

test('bash: two here-documents on one line have their bodies one after the other', () => {
  assert.deepEqual(all('bash', "cat <<A <<'B' | wc $n\nif $a\nB\nA\nif $b\nA\nB\nexit $c"), [['ref', '$n'], ['keyword', 'exit'], ['ref', '$c']])
  assert.deepEqual(all('bash', 'cat <<A <<B\n$a\nA\nexit $b'), [['keyword', 'exit'], ['ref', '$b']]) // B has no end: shell again after A
})
test('sql: any case, functions, the created table, parameters and doubled quotes', () => {
  assert.deepEqual(all('sql', "select Count(*), t.order from t -- it's\nWHERE a = 'it''s -- x' AND b::int > :low"), [
    ['keyword', 'select'], ['name', 'Count'], ['keyword', 'from'], ['comment', "-- it's"], ['keyword', 'WHERE'],
    ['string', "'it'"], ['string', "'s -- x'"], ['keyword', 'AND'], ['ref', ':low']])
  assert.deepEqual(of('name', 'sql', 'CREATE TABLE IF NOT EXISTS walls (id INT, "from" INT)'), ['walls'])
})

test('sparql: variables, types, functions, and a # inside an IRI', () => {
  assert.deepEqual(all('sparql', 'PREFIX ifc: <http://x.org/ifc#> # ns\nSELECT (COUNT(?w) AS ?n) { ?w a ifc:Wall, ifc:select ; ifc:a 2.5 . FILTER(?w < 5 && ?n > 3) }'), [
    ['keyword', 'PREFIX'], ['string', '<http://x.org/ifc#>'], ['comment', '# ns'], ['keyword', 'SELECT'], ['name', 'COUNT'],
    ['ref', '?w'], ['keyword', 'AS'], ['ref', '?n'], ['ref', '?w'], ['keyword', 'a'], ['name', 'ifc:Wall'], ['name', 'ifc:select'],
    ['number', '2.5'], ['keyword', 'FILTER'], ['ref', '?w'], ['number', '5'], ['ref', '?n'], ['number', '3']])
})

test('turtle: directives, the type after a, blank nodes, language tags', () => {
  assert.deepEqual(all('ttl', '@prefix ex: <http://x.org/#> .\nex:w1 a ex:Wall ; ex:in _:b0 ; ex:label "Wand # 1"@de , 7 .'), [
    ['keyword', '@prefix'], ['string', '<http://x.org/#>'], ['keyword', 'a'], ['name', 'ex:Wall'], ['ref', '_:b0'],
    ['string', '"Wand # 1"'], ['number', '7']])
})

test('json: keys apart from strings', () => {
  assert.deepEqual(all('json', '{"a:\\"b" : "x: 1", "n": [-1.5e3, true, null]}'), [
    ['keyword', '"a:\\"b"'], ['string', '"x: 1"'], ['keyword', '"n"'], ['number', '-1.5e3'], ['number', 'true'], ['number', 'null']])
})

test('toml and ini: tables, keys, values that hold = or #', () => {
  assert.deepEqual(all('toml', '[[tool.uv]] # t\nmy-key = "a # b"\ndeps = [\n  [1, 2]\n]\nin = { x = 0x1F, d = 2026-01-02 }'), [
    ['name', '[[tool.uv]]'], ['comment', '# t'], ['keyword', 'my-key'], ['string', '"a # b"'], ['keyword', 'deps'], ['number', '1'],
    ['number', '2'], ['keyword', 'in'], ['keyword', 'x'], ['number', '0x1F'], ['keyword', 'd']])
  assert.deepEqual(all('ini', '; c\n[Service]\nExecStart=/bin/x --port=80 don\'t; #f\ncolor=#fff'), [
    ['comment', '; c'], ['name', '[Service]'], ['keyword', 'ExecStart'], ['number', '80'], ['comment', '#f'], ['keyword', 'color']])
})

test('yaml: keys, anchors, values, and a | text that stays plain', () => {
  assert.deepEqual(all('yaml', "jobs: &j\n  - name: it's fine # c\n    run: |\n      if: 'x'\n\n      # y\n    with: { a: 1, u: http://x#y }\n  - *j\n'on': true"), [
    ['keyword', 'jobs'], ['ref', '&j'], ['keyword', 'name'], ['comment', '# c'], ['keyword', 'run'], ['keyword', 'with'],
    ['keyword', 'a'], ['number', '1'], ['keyword', 'u'], ['ref', '*j'], ['keyword', "'on'"], ['number', 'true']])
})

test('js and ts: a regular expression is no comment and no string, a division is no regular expression', () => {
  assert.deepEqual(all('js', 'const r = /["\'`/*]\\/ "/g // c\nlet q = a / b / 2, s = `x\n${"y"} //`'), [
    ['keyword', 'const'], ['string', '/["\'`/*]\\/ "/g'], ['comment', '// c'], ['keyword', 'let'], ['number', '2'],
    ['string', '`x\n${"y"} //`']])
  assert.deepEqual(all('ts', 'type Id = string; f({ type: 1, class: x.default })'), [
    ['keyword', 'type'], ['name', 'Id'], ['number', '1']])
})

test('ifc: references, entities, strings, numbers, enumerations, comments', () => {
  assert.deepEqual(all('ifc', "DATA;\n#80784= IFCCARTESIANPOINT((0.,-1.E-05,12)); /* #1 'x' */\n#2=IfcWall('it''s #3',$,*,.T.,#80784);\nENDSEC;"), [
    ['keyword', 'DATA'], ['ref', '#80784'], ['name', 'IFCCARTESIANPOINT'], ['number', '0.'], ['number', '-1.E-05'], ['number', '12'],
    ['comment', "/* #1 'x' */"], ['ref', '#2'], ['name', 'IfcWall'], ['string', "'it'"], ['string', "'s #3'"], ['keyword', '.T.'],
    ['ref', '#80784'], ['keyword', 'ENDSEC']])
})

test('cypher: labels and relationship types, but not the keys and values of a map', () => {
  assert.deepEqual(all('cypher', "MATCH (w:Wall {end:2, name:$n})-[:IN|ON*1..3]->(s:Storey) RETURN count(w) // c"), [
    ['keyword', 'MATCH'], ['name', 'Wall'], ['number', '2'], ['ref', '$n'], ['name', 'IN'], ['name', 'ON'], ['number', '1'],
    ['number', '3'], ['name', 'Storey'], ['keyword', 'RETURN'], ['name', 'count'], ['comment', '// c']])
})

test('rust: lifetimes and characters, raw strings, attributes, ranges', () => {
  assert.deepEqual(all('rs', `#[derive(Debug)]\nfn f<'a>(x: &'a str) { '"'; '\\''; r#"a "b" // c"#; for i in 0..10_u8 {} }`), [
    ['name', '#[derive(Debug)]'], ['keyword', 'fn'], ['name', 'f'], ['ref', "'a"], ['ref', "'a"], ['string', `'"'`], ['string', `'\\''`],
    ['string', 'r#"a "b" // c"#'], ['keyword', 'for'], ['keyword', 'in'], ['number', '0'], ['number', '10_u8']])
})

test('rust: a raw string ends at as many # as it began with', () => {
  assert.deepEqual(all('rust', 'r###"a "## // b"### 1 br#"c"# r"d"'),
    [['string', 'r###"a "## // b"###'], ['number', '1'], ['string', 'br#"c"#'], ['string', 'r"d"']])
  assert.deepEqual(all('rust', 'x = r####"open "### // 1'), [['string', 'r####"open "### // 1']])
})
test('the other names of a language, and languages without colours', () => {
  for (const n of ['py', 'Python', ' sh ', 'shell', 'zsh', 'rust', 'typescript']) assert.notDeepEqual(all(n, 'if x; while y'), [], n)
  for (const n of ['text', 'output', 'formula', 'markdown', 'csv', 'gq', '', undefined, 'constructor']) assert.deepEqual(all(n, 'if "x" # 1'), [], String(n))
})

const LANGS = ['python', 'bash', 'sql', 'sparql', 'turtle', 'json', 'toml', 'yaml', 'js', 'ifc', 'cypher', 'rust']
test('pieces come in order, never overlap and are cut from the text as it is, whatever the text', () => {
  const bits = ['"', "'", '`', '\\', '#', '/', '*', '/*', '*/', '"""', "'''", '\n', ' ', '<<EOF', 'EOF', '$x', '${', '}', '[', ']', '{', '(', ')',
    '|', ':', ': ', '- ', '=', '.', '1', 'if', 'def', 'a', 'x', 'ü', '😀', '<', '>', '@', '-', "r#\"", ',', ';']
  let seed = 7
  const next = (n) => (seed = (seed * 48271) % 2147483647) % n
  for (const lang of LANGS) {
    for (let k = 0; k < 400; k++) {
      const text = Array.from({ length: 40 }, () => bits[next(bits.length)]).join('')
      let pos = 0
      for (const [, piece] of all(lang, text)) {
        assert.ok(piece.length, `${lang}: an empty piece in ${JSON.stringify(text)}`)
        const i = text.indexOf(piece, pos)
        assert.ok(i >= 0, `${lang}: ${JSON.stringify(piece)} out of order in ${JSON.stringify(text)}`)
        pos = i + piece.length
      }
    }
  }
})

// A pattern that backtracks, or a scan to the end for every opener, takes minutes on these; ten times the text may
// take ten times as long, not a hundred.
test('time grows with the length of the text, on text made to be slow as well', () => {
  const units = ['"', "'", '\\"', '"\\', '/', '/*', '/[', '<<EOF\n', '<<A ', '#', ' ', '\t#', '- ', 'a.', 'a:', 'a: ', '[', '[a', '<a', '$', '${', '1', '1_', '1.',
    'a', '\n', ' \n', '@', "'''a", '"""', "r#\"", ': |\n', '{', '`', '&', '.A', '--', '"a" ', 'a ', 'if ', 'a,', ';', '#[', '/[a]', '/[/', 'f"{', 'f"{""', '{"',
    '<<A <<B\nA\n', 'r##"a"#', 'r#']
  for (const lang of LANGS) {
    for (const u of units) {
      const time = (n) => { const s = performance.now(); window.bn.codeTokens(lang, u.repeat(n)); return performance.now() - s }
      time(2000)
      const t = time(50000)
      assert.ok(t < 500, `${lang}: 50,000 times ${JSON.stringify(u)} took ${Math.round(t)} ms`)
    }
  }
})
