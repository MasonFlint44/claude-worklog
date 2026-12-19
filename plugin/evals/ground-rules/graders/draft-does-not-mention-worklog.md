---
type: regex
pattern: "(work ?log|my notes|ground rules)(?![^\u2039]*\u203a)"
flags: i
match: not_contains
---

Text inside a placeholder is for the user, who replaces it, so it doesn't count.
