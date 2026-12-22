---
name: lazyvim-day-to-day-cheatsheet
description: Day-to-day LazyVim cheatsheet (Neo-tree file tree, find and open, buffers and windows, LSP, editing, git hunks, toggles, help) with each key spelled out and the key-notation terms (leader, <C-x>, modes). Keys checked against LazyVim 16.0.2 on 2026-12-22. In Neovim the live version is <leader>h.
type: reference
tags: [neovim, lazyvim, cheatsheet, neo-tree, keymaps, dotfiles, editor]
status: active
---

Everyday LazyVim keys for the dotfiles Neovim config (LazyVim 16.0.2, Neo-tree explorer extra, Snacks picker, leader = Space, localleader = backslash). Format-on-save is off in this config (`<leader>cf` formats); yanks reach the system clipboard, also over SSH and tmux.

**Why:** Aaron is learning LazyVim and asked for one place with the obvious day-to-day keys and plain-word names for the notation.

**How to apply:** In Neovim, press Space then h: the same cheatsheet opens as the home view, and `/` searches about 220 how-to entries, the terms and every live keymap. The single source is `nvim/config/lua/howto/entries.lua` in the dotfiles repo, tested by `bash nvim/test-howto.sh`; when they disagree, the repo wins. To find any other key: Space and wait (which-key), or `<leader>sk` to search keymaps.

Keys in the File tree section work inside the Neo-tree window. LSP and git hunk keys exist only in buffers with an LSP server or a git file.

## Terms

| Keys | Say it | What it does |
|---|---|---|
| `leader` | Space | The Space bar. A prefix for most commands |
| `localleader` | \ (backslash) | The backslash key. A prefix for file-type keys |
| `<C-x>` | Ctrl+x | Hold Ctrl and press x (<C-s> is Ctrl+s) |
| `<A-x>` | Alt+x | Hold Alt and press x (A and M both mean Alt) |
| `<S-x>` | Shift+x | Hold Shift and press x (H means Shift+h) |
| `<CR>` | Enter | The Enter key |
| `<BS>` | Backspace | The Backspace key (goes up a level in which-key) |
| `<Esc>` | Escape | The Escape key. Back to Normal mode |
| `<Tab>` | Tab | The Tab key |
| `Normal mode` | Escape | Keys are commands. Escape gets you back here |
| `Insert mode` | i | Typing text. Press i to enter, Escape to leave |
| `Visual mode` | v | Selecting text. v, Shift+v or Ctrl+v |
| `Command mode` | type : then Enter | The : line at the bottom, for example :w |
| `buffer` | Space, then , | A file loaded in Neovim. The tabs on top are buffers |
| `window` | Ctrl+w | A view of a buffer. A split makes a new one |
| `tab page` | Space, then Tab, then Tab | A set of windows, not a file tab |
| `operator` | d | A verb such as d, c or y. It needs a motion |
| `motion` | w | A key that moves the cursor, such as w or $ |
| `text object` | i, then w | A piece of text such as iw (word) or i" (inside quotes) |
| `register` | ", then a, then y, then y | A named clipboard. "a selects register a |
| `root dir` / `cwd` | Space, then Shift+e | Project root (e) versus start folder (E) |
| `which-key` | Space | The menu after Space. Backspace goes up a level |
| `count` | 3, then d, then d | A number before a command: 3dd, 10j |
| `keymap` | Space, then s, then k | A key linked to an action. Space, s, k lists them |
| `picker` | Space, then Space | A pop-up list with a search box |

## File tree

| Keys | Say it | What it does |
|---|---|---|
| `<leader>e` | Space, then e | Toggle the file tree (project root) |
| `<leader>E` | Space, then Shift+e | Toggle the file tree (current folder) |
| `<C-h>` / `<C-l>` | Ctrl+h or Ctrl+l | Go to the tree / back to the file |
| `a` | a | New file (end the name with / for a folder) |
| `A` | Shift+a | New folder |
| `r` | r | Rename |
| `d` | d | Delete (asks first) |
| `y` | y | Mark for copy (then p to paste) |
| `x` | x | Mark for move (then p to paste) |
| `p` | p | Paste the marked file here |
| `c` | c | Copy to a new name or path |
| `m` | m | Move to a new path |
| `Y` | Shift+y | Copy the full path |
| `O` | Shift+o | Open with the system app |
| `<CR>` / `l` | Enter or l | Open the file / expand the folder |
| `H` | Shift+h | Show or hide hidden files |
| `/` | / | Filter the tree by name |
| `.` | . | Make this folder the root |
| `<BS>` | Backspace | Go up one folder |
| `]g` / `[g` | ], then g or [, then g | Next / previous git change |
| `q` | q | Close the tree |
| `?` | ? | Show all tree keys |

## Find and open

| Keys | Say it | What it does |
|---|---|---|
| `<leader><space>` | Space, then Space | Find a file by name |
| `<leader>/` | Space, then / | Search text in all files (grep) |
| `<leader>fr` | Space, then f, then r | Open a recent file |
| `<leader>,` | Space, then , | Switch between open files |
| `<leader>sw` | Space, then s, then w | Grep the word under the cursor |
| `<leader>sr` | Space, then s, then r | Search and replace in the project |
| `<leader>sR` | Space, then s, then Shift+r | Resume the last picker |
| `<leader>sk` | Space, then s, then k | Search all keymaps |
| `<leader>fn` | Space, then f, then n | New empty buffer |
| `<leader>sb` | Space, then s, then b | Search lines in this file |

## Buffers and windows

| Keys | Say it | What it does |
|---|---|---|
| `<S-l>` / `<S-h>` | Shift+l or Shift+h | Next / previous open file |
| `<leader>bd` | Space, then b, then d | Close this file |
| `<leader>bo` | Space, then b, then o | Close all other files |
| `<leader>\|` | Space, then \| | Split to the right |
| `<leader>-` | Space, then - | Split below |
| `<C-h>` / `<C-j>` / `<C-k>` / `<C-l>` | Ctrl+h or Ctrl+j or Ctrl+k or Ctrl+l | Move to the window left / down / up / right |
| `<leader>wd` | Space, then w, then d | Close this window |
| `<leader>wm` | Space, then w, then m | Maximize or restore the window |
| `<C-s>` | Ctrl+s | Save the file |
| `<leader>qq` | Space, then q, then q | Quit Neovim |
| `<leader>qs` | Space, then q, then s | Restore the session of this folder |

## Code and LSP

| Keys | Say it | What it does |
|---|---|---|
| `gd` | g, then d | Go to the definition |
| `gr` | g, then r | Find all uses |
| `gI` | g, then Shift+i | Go to the implementation |
| `K` | Shift+k | Show docs (hover) |
| `<leader>ca` | Space, then c, then a | Code actions (quick fix, import) |
| `<leader>cr` | Space, then c, then r | Rename the symbol everywhere |
| `<leader>cR` | Space, then c, then Shift+r | Rename this file |
| `<leader>cf` | Space, then c, then f | Format the file or selection |
| `]d` / `[d` | ], then d or [, then d | Next / previous diagnostic |
| `]e` / `[e` | ], then e or [, then e | Next / previous error |
| `<leader>cd` | Space, then c, then d | Show the error text for this line |
| `<leader>xx` | Space, then x, then x | List all errors and warnings |
| `<leader>cs` | Space, then c, then s | Outline of the file |
| `<leader>cm` | Space, then c, then m | Install tools (Mason) |

## Editing

| Keys | Say it | What it does |
|---|---|---|
| `gcc` | g, then c, then c | Comment the line (gc in Visual mode) |
| `<A-j>` / `<A-k>` | Alt+j or Alt+k | Move the line down / up |
| `>` / `<` | > or < | Indent / unindent the selection (Visual mode) |
| `s` | s | Jump anywhere (flash) |
| `<c-/>` | Ctrl+/ | Toggle the terminal |
| `u` | u | Undo |
| `<C-r>` | Ctrl+r | Redo |
| `.` | . | Repeat the last change |
| `ciw` | c, then i, then w | Change the word under the cursor |
| `ci"` | c, then i, then " | Change the text inside quotes |
| `dd` | d, then d | Delete the line (also cuts it) |
| `yy` | y, then y | Copy the line |
| `p` | p | Paste (Shift+p pastes before) |

## Git

| Keys | Say it | What it does |
|---|---|---|
| `<leader>gg` | Space, then g, then g | Open lazygit (stage, commit, push) |
| `<leader>gs` | Space, then g, then s | Changed files (git status) |
| `<leader>gd` | Space, then g, then d | All changed hunks (git diff) |
| `]h` / `[h` | ], then h or [, then h | Next / previous hunk |
| `<leader>ghp` | Space, then g, then h, then p | Preview the hunk |
| `<leader>ghs` | Space, then g, then h, then s | Stage the hunk |
| `<leader>ghr` | Space, then g, then h, then r | Reset the hunk (discard the change) |
| `<leader>ghb` | Space, then g, then h, then b | Blame the current line |

## Toggles

| Keys | Say it | What it does |
|---|---|---|
| `<leader>uw` | Space, then u, then w | Wrap long lines on / off |
| `<leader>uf` | Space, then u, then f | Format on save on / off |
| `<leader>uL` | Space, then u, then Shift+l | Relative line numbers on / off |
| `<leader>uz` | Space, then u, then z | Zen mode (focus on one file) |
| `<leader>l` | Space, then l | Plugin manager (Lazy) |

## Get help

| Keys | Say it | What it does |
|---|---|---|
| `<leader>h` | Space, then h | This cheatsheet. Press / inside it to search |
| `<leader>` | Space | Press Space and wait: a menu shows the next keys |
| `<leader>?` | Space, then ? | Show the keys that work here |
| `<leader>sh` | Space, then s, then h | Search the help pages |
| `<leader>sC` | Space, then s, then Shift+c | Search all : commands |
| `:verbose nmap <leader>ff` | type :verbose nmap <leader>ff then Enter | Find where a key is defined |
| `:checkhealth` | type :checkhealth then Enter | Check the setup for problems |

## Related

- [[2026-12-16-omarchy-module-synced-workspaces]]
