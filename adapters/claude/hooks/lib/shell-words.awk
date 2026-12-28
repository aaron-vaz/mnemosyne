# Splits a shell command into simple commands, one per line, words separated by
# \037. A line "(" or ")" opens or closes a subshell. Quotes are removed,
# comments, redirections and heredoc bodies dropped, and command substitutions
# listed as subshells ahead of the command that holds them. $VAR stays literal.
{ src = src $0 "\n" }
END { n = length(src); pos = 1; scan("") }

function ch(o) { return substr(src, pos + o, 1) }

function add_word(d) {
  if (!have[d]) return
  if (skip[d]) skip[d] = 0
  else {
    gsub(/\n/, " ", word[d]); gsub(/\037/, " ", word[d])
    line[d] = (count[d]++ ? line[d] "\037" : "") word[d]
  }
  word[d] = ""; have[d] = 0
}

function flush(d) {
  add_word(d)
  if (count[d]) print line[d]
  line[d] = ""; count[d] = 0; skip[d] = 0
}

function put(d, s) { word[d] = word[d] s; have[d] = 1 }

function subshell(stop) {
  print "("
  scan(stop)
  print ")"
}

function heredocs(   i, end, text) {
  for (i = 1; i <= docs; i++) {
    while (pos <= n) {
      end = index(substr(src, pos), "\n")
      text = substr(src, pos, end - 1)
      pos += end
      if (dash[i]) sub(/^\t+/, "", text)
      if (text == delim[i]) break
    }
  }
  docs = 0
}

function delimiter(   c, s) {
  dash[docs + 1] = 0
  if (ch(0) == "-") { dash[docs + 1] = 1; pos++ }
  while (ch(0) == " " || ch(0) == "\t") pos++
  while (pos <= n) {
    c = ch(0)
    if (c ~ /[ \t\n;&|()<>]/) break
    if (c != "\"" && c != "'" && c != "\\") s = s c
    pos++
  }
  if (s != "") delim[++docs] = s
}

function dollar(d) {
  if (ch(1) == "(" && ch(2) == "(") {
    pos++
    if (arithmetic(d)) return
    pos--
  }
  if (ch(1) == "(") { pos += 2; subshell(")"); put(d, "$_") }
  else { put(d, "$"); pos++ }
}

# Skips "((...))" at pos, so that its << is not read as a heredoc. False, and
# nothing skipped, when the closing parentheses are not adjacent: subshells.
function arithmetic(d,   i, c, open) {
  for (i = pos; i <= n; i++) {
    c = substr(src, i, 1)
    if (c == "(") open++
    else if (c == ")" && --open == 0) break
  }
  if (i > n || substr(src, i - 1, 1) != ")") return 0
  put(d, "$_")
  pos = i + 1
  return 1
}

# $'...', where a backslash escapes a quote.
function ansi_quoted(d,   c) {
  have[d] = 1
  pos += 2
  while (pos <= n) {
    c = ch(0)
    if (c == "'") { pos++; return }
    if (c == "\\") { put(d, ch(1)); pos += 2 }
    else { put(d, c); pos++ }
  }
}

function double_quoted(d,   c) {
  have[d] = 1
  pos++
  while (pos <= n) {
    c = ch(0)
    if (c == "\"") { pos++; return }
    if (c == "\\" && index("$`\"\\\n", ch(1))) { if (ch(1) != "\n") put(d, ch(1)); pos += 2 }
    else if (c == "$") dollar(d)
    else if (c == "`") { pos++; subshell("`"); put(d, "$_") }
    else { put(d, c); pos++ }
  }
}

function scan(stop,   d, c, end) {
  d = ++depth
  word[d] = ""; line[d] = ""; have[d] = 0; count[d] = 0; skip[d] = 0
  while (pos <= n) {
    c = ch(0)
    if (c == stop) { pos++; break }
    if (c == " " || c == "\t") { add_word(d); pos++ }
    else if (c == "\n") { flush(d); pos++; if (docs) heredocs() }
    else if (c == ";" || c == "|" || (c == "&" && ch(1) != ">")) { flush(d); pos++ }
    else if (c == "(") {
      flush(d)
      if (ch(1) == "(" && arithmetic(d)) flush(d)
      else { pos++; subshell(")") }
    }
    else if (c == ")") { flush(d); pos++ }
    else if (c == "#" && !have[d]) { while (pos <= n && ch(0) != "\n") pos++ }
    else if (c == "<" && ch(1) == "<" && ch(2) != "<") { add_word(d); pos += 2; delimiter() }
    else if (c == "<" || c == ">" || c == "&") {
      if (word[d] ~ /^[0-9]+$/) { word[d] = ""; have[d] = 0 }
      add_word(d)
      if (ch(1) == "(") { pos += 2; subshell(")"); continue }
      while (ch(0) ~ /[<>&|]/) pos++
      skip[d] = 1
    }
    else if (c == "'") {
      end = index(substr(src, pos + 1), "'")
      if (!end) end = n - pos + 1
      put(d, substr(src, pos + 1, end - 1))
      pos += end + 1
    }
    else if (c == "\"") double_quoted(d)
    else if (c == "\\") { if (ch(1) != "\n") put(d, ch(1)); pos += 2 }
    else if (c == "$" && ch(1) == "'") ansi_quoted(d)
    else if (c == "$") dollar(d)
    else if (c == "`") { pos++; subshell("`"); put(d, "$_") }
    else { put(d, c); pos++ }
  }
  flush(d)
  depth--
}
