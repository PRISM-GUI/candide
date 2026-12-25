-- Runs in Neovim, sent once by Candide (neovim_window.py): docs/superpowers/specs/2026-12-25-neovim-design.md.
-- It reports what happens to Candide's buffers, and does what Candide asks through the global `_candide`.
local channel, project = ...
local api, fn = vim.api, vim.fn
local buffers = {} -- by path: { number, generation (of its text, one more each time it is set again), count (its changes since) }
local paths = {} -- by buffer number
local main, second -- the window that has the file shown, and the one that keeps Neovim alive after :q
local empty -- the buffer of `second`
local shown -- the path in `main`
local placed = 0 -- the last cursor Candide sent
local rows -- of the editor that shows it
local busy = false -- this file is moving windows and buffers itself
local own = false -- the change being made is Candide's
local opening = false -- Candide is asked to show another file: the keys that come now are for it
local OPENING_MS = 10000

local function tell(name, ...)
  vim.rpcnotify(channel, name, ...)
end

local function quietly(work)
  local before = busy
  busy = true
  local ok, message = pcall(work)
  busy = before
  if not ok then
    tell('say', tostring(message))
  end
end

-- Where the character at a byte (from 0) ends.
local function after(line, byte)
  local text = fn.getline(line)
  return byte >= #text and #text or byte + #fn.strpart(text, byte, 1, true)
end

-- What is selected, as places between characters: line and byte from 0, the anchor then the caret.
local function selection(mode, line, byte)
  local start = fn.getpos('v')
  local from, at = start[2], start[3] - 1
  if mode == 'V' or mode == 'S' then
    if from <= line then
      return from - 1, 0, line - 1, #fn.getline(line)
    end
    return from - 1, #fn.getline(from), line - 1, 0
  end
  if from < line or (from == line and at <= byte) then
    return from - 1, at, line - 1, after(line, byte)
  end
  return from - 1, after(from, at), line - 1, byte
end

-- Each line of a visual block: line, first byte, byte after the last.
local function block()
  local rows = {}
  for _, row in ipairs(fn.getregionpos(fn.getpos('v'), fn.getpos('.'), { type = '\22', exclusive = false })) do
    local line, first, last = row[1][2], row[1][3], row[2][3]
    if first > 0 then
      rows[#rows + 1] = { line - 1, first - 1, after(line, last - 1) }
    end
  end
  return rows
end

local function shows_file()
  return shown and buffers[shown] and api.nvim_win_is_valid(main) and api.nvim_win_get_buf(main) == buffers[shown].number
end

local function state()
  if not shows_file() then
    return
  end
  local mode = api.nvim_get_mode().mode
  local at = api.nvim_win_get_cursor(main)
  local line, byte = at[1], at[2]
  local kind = mode:sub(1, 1)
  local visual = kind:find('[vVsS\22\19]') ~= nil and api.nvim_get_current_win() == main
  local aline, abyte, cline, cbyte = line - 1, byte, line - 1, byte
  if visual then
    aline, abyte, cline, cbyte = selection(kind, line, byte)
  end
  local top = fn.line('w0', main) - 1
  tell('state', placed, shown, mode, { aline, abyte }, { cline, cbyte }, kind == '\22' and block() or {}, top)
end

-- The pattern as it is told to look, whatever 'ignorecase' says by itself.
local function cased(pattern)
  local small = vim.o.ignorecase and not (vim.o.smartcase and pattern:gsub('\\%a', ''):find('%u'))
  return (small and '\\c' or '\\C') .. pattern
end

-- "/pattern/replacement/flags", as `:s` takes it; the parts not typed yet are nil.
local function parts_of(argument)
  local sign, parts, at = argument:sub(1, 1), { '' }, 2
  if sign == '' or sign:find('[%w%s"|\\]') then
    return nil
  end
  while at <= #argument do
    local letter = argument:sub(at, at)
    if letter == '\\' and at < #argument then
      local next_one = argument:sub(at + 1, at + 1)
      parts[#parts] = parts[#parts] .. (next_one == sign and sign or letter .. next_one)
      at = at + 1
    elseif letter == sign and #parts < 3 then
      parts[#parts + 1] = ''
    else
      parts[#parts] = parts[#parts] .. letter
    end
    at = at + 1
  end
  return parts
end

-- What is looked for now, and where: typed after `/`, `?` or `:s`, or the last search while 'hlsearch' shows it.
local function looked_for()
  local all = { 1, api.nvim_buf_line_count(buffers[shown].number) }
  if api.nvim_get_mode().mode:sub(1, 1) ~= 'c' then
    return vim.o.hlsearch and vim.v.hlsearch == 1 and fn.getreg('/') or '', all
  end
  local kind, typed = fn.getcmdtype(), fn.getcmdline()
  if kind == '/' or kind == '?' then
    return vim.o.incsearch and (parts_of(kind .. typed) or { '' })[1] or '', all
  end
  local ok, command = pcall(api.nvim_parse_cmd, kind == ':' and vim.o.inccommand ~= '' and typed or '', {})
  if not ok or command.cmd ~= 'substitute' or not command.args[1] then
    return '', all
  end
  local parts = parts_of(command.args[1]) or { '' }
  local range, here = command.range or {}, api.nvim_win_get_cursor(main)[1]
  local first = range[1] or here
  return parts[1], { first, range[2] or first }, parts[2], parts[3]
end

local MOST_FOUND, MOST_LINES, MOST_CHANGED = 2000, 3000, 200

-- What each line found would be; not `\=`, which would run its expression at each letter typed.
local function changed_lines(number, found, pattern, replacement, flags)
  local changed, before = {}, nil
  if not replacement or replacement:sub(1, 2) == '\\=' then
    return changed
  end
  for _, place in ipairs(found) do
    if place[1] ~= before and #changed < MOST_CHANGED then
      before = place[1]
      local text = api.nvim_buf_get_lines(number, before, before + 1, false)[1]
      local ok, new = pcall(fn.substitute, text, pattern, replacement, flags and flags:find('g') and 'g' or '')
      changed[#changed + 1] = ok and { before, fn.strcharpart(new, 0, 200) } or nil
    end
  end
  return changed
end

local told_found = ''
local function find()
  local number = buffers[shown].number
  local ok, pattern, range, replacement, flags = pcall(looked_for)
  if not ok or pattern == '' then
    pattern, range = '', { 1, 1 }
  end
  local middle = math.floor(api.nvim_win_get_cursor(main)[1] / MOST_LINES) * MOST_LINES
  local first, last = math.max(range[1], middle - MOST_LINES, 1), math.min(range[2], middle + 2 * MOST_LINES)
  local about = { shown, pattern, first, last, replacement or '\1', flags or '', pattern ~= '' and api.nvim_buf_get_changedtick(number) or 0 }
  local key = table.concat(about, '\0')
  if key == told_found then
    return
  end
  told_found = key
  local found = {}
  if pattern ~= '' and first <= last then
    local looked, matches = pcall(fn.matchbufline, number, cased(pattern), first, last)
    for _, match in ipairs(looked and matches or {}) do
      if match.text ~= '' and #found < MOST_FOUND then
        found[#found + 1] = { match.lnum - 1, match.byteidx, match.byteidx + #match.text }
      end
    end
  end
  tell('found', shown, buffers[shown].generation, found, changed_lines(number, found, cased(pattern), replacement, flags))
end

local waiting = false
local function state_soon()
  if not waiting then
    waiting = true
    vim.schedule(function()
      waiting = false
      state()
      if shows_file() then
        find()
      end
    end)
  end
end

local function watch(path)
  local buffer = buffers[path]
  local number, generation = buffer.number, buffer.generation
  api.nvim_buf_attach(number, false, {
    on_lines = function(_, _, _, first, last, new_last)
      if buffers[path] ~= buffer or buffer.generation ~= generation then
        return true
      end
      buffer.count = buffer.count + 1
      local lines = api.nvim_buf_get_lines(number, first, new_last, false)
      tell('lines', path, generation, own, first, last, lines, api.nvim_buf_line_count(number))
    end,
  })
end

local function text_of(number)
  return table.concat(api.nvim_buf_get_lines(number, 0, -1, false), '\n')
end

-- `:w other`, `:1,3w other`: Candide writes it, and the file shown stays.
local function write_other(name, first, last)
  tell('write', name, api.nvim_buf_get_lines(0, first - 1, last, false), vim.v.cmdbang == 1)
end

local function save(event)
  local path = paths[event.buf]
  if event.match ~= api.nvim_buf_get_name(event.buf) then
    write_other(event.match, 1, -1)
    return
  end
  tell('save', path, fn.sha256(text_of(event.buf)))
  vim.bo[event.buf].modified = false
end

-- A second window: closing the first does not end Neovim.
local function keep_second()
  if second and api.nvim_win_is_valid(second) then
    return
  end
  second = api.nvim_open_win(empty, false, { split = 'below', win = main })
end

local function only_main()
  local others = false
  for _, tab in ipairs(api.nvim_list_tabpages()) do
    for _, window in ipairs(api.nvim_tabpage_list_wins(tab)) do
      if window ~= main and window ~= second and api.nvim_win_get_config(window).relative == '' then
        others = pcall(api.nvim_win_close, window, true) or others
      end
    end
  end
  if others then
    tell('say', 'Neovim\'s other windows are not shown in Candide')
  end
end

-- `main` again, with the file shown, and no window that Candide cannot show.
local function settle()
  quietly(function()
    if not api.nvim_win_is_valid(main) then
      main = api.nvim_open_win(empty, true, { split = 'above', win = second })
    end
    keep_second()
    api.nvim_set_current_win(main)
    only_main()
    api.nvim_win_set_buf(main, shown and buffers[shown] and buffers[shown].number or empty)
    vim.wo[main].wrap, vim.wo[main].foldenable, vim.wo[main].diff = false, false, false
    if rows then
      api.nvim_win_set_height(main, rows)
    end
  end)
  state_soon()
end

-- The keys wait in Neovim's input until Candide has shown the file, or said that it cannot.
local function open_there(name, at)
  opening = true
  tell('open', name, at[1] - 1, at[2])
  vim.wait(OPENING_MS, function()
    return not opening
  end, 5)
  opening = false
end

-- Neovim went to a buffer that Candide did not ask for: `:e`, `gf`, a jump, `:help`.
local function strayed(number)
  if not api.nvim_buf_is_valid(number) or number == empty then
    return
  end
  local path, name = paths[number], api.nvim_buf_get_name(number)
  local at = api.nvim_win_get_cursor(0)
  if path then
    if path ~= shown then
      open_there(name, at)
    end
  elseif vim.bo[number].buftype == '' and name ~= '' then
    quietly(function()
      settle()
      api.nvim_buf_delete(number, { force = true })
    end)
    open_there(name, at)
  else
    local what = vim.bo[number].buftype
    tell('say', 'Neovim\'s own windows are not shown in Candide' .. (what ~= '' and ' (' .. what .. ')' or ''))
  end
end

local group = api.nvim_create_augroup('candide', {})
local function on(events, callback, more)
  api.nvim_create_autocmd(events, vim.tbl_extend('force', { group = group, callback = callback }, more or {}))
end

on({ 'CursorMoved', 'CursorMovedI', 'ModeChanged', 'TextChanged', 'TextChangedI', 'WinScrolled', 'CmdlineChanged', 'CmdlineLeave' }, state_soon)
on('OptionSet', state_soon, { pattern = 'hlsearch' })
on('BufFilePost', function(event) -- `:saveas`, `:file`: the buffer stays the file it is
  local path = paths[event.buf]
  if not busy and path and buffers[path].name then
    quietly(function()
      api.nvim_buf_set_name(event.buf, buffers[path].name)
    end)
    tell('say', 'Rename the file in Candide')
  end
end)
-- The keys typed after the one that left the file: they are for the next one.
local function typed_ahead()
  local keys = {}
  while true do
    local ok, key = pcall(fn.getcharstr, 0)
    if not ok or key == '' then
      return table.concat(keys)
    end
    keys[#keys + 1] = key:sub(1, 1) == '\128' and key or key:gsub('\128', '\128\254X') -- a special key, or the text of one
  end
end

on('BufEnter', function(event)
  if not busy and api.nvim_win_get_config(0).relative == '' and not (shown and paths[event.buf] == shown and api.nvim_get_current_win() == main) then
    local ahead = typed_ahead()
    vim.schedule(function()
      if not busy and api.nvim_get_current_buf() == event.buf then
        strayed(event.buf)
      end
      settle()
      api.nvim_feedkeys(ahead, 'nit', false)
    end)
  end
end)
on({ 'WinNew', 'WinEnter' }, function()
  if busy or api.nvim_win_get_config(0).relative ~= '' or api.nvim_get_current_win() == main then
    return
  elseif api.nvim_get_current_win() == second and api.nvim_win_is_valid(main) then
    api.nvim_set_current_win(main) -- at once: the next key is for the file
  else
    vim.schedule(settle)
  end
end)
on('WinClosed', function(event)
  local window = tonumber(event.match)
  if busy or (window ~= main and window ~= second) then
    return
  end
  if window == main and shown and paths[api.nvim_win_get_buf(main)] == shown then
    tell('close', shown)
  end
  vim.schedule(settle)
end)

_candide = {}

-- After all that the keys sent before it began.
function _candide.sync()
  vim.schedule(function()
    tell('synced')
  end)
end

function _candide.opened()
  opening = false
end

function _candide.open(path, lines, options)
  local number = api.nvim_create_buf(true, false)
  buffers[path], paths[number] = { number = number, generation = 0, count = 0 }, path
  quietly(function()
    api.nvim_buf_set_name(number, options.name)
  end)
  vim.bo[number].undolevels = -1
  api.nvim_buf_set_lines(number, 0, -1, false, lines)
  vim.bo[number].undolevels = api.nvim_get_option_value('undolevels', { scope = 'global' })
  vim.bo[number].buftype, vim.bo[number].swapfile, vim.bo[number].modified = 'acwrite', false, false
  buffers[path].name = api.nvim_buf_get_name(number)
  on('BufWriteCmd', save, { buffer = number })
  on('FileWriteCmd', function(event)
    write_other(event.match, fn.line("'["), fn.line("']"))
  end, { buffer = number })
  on('BufReadCmd', function()
    buffers[path].generation = -1
    tell('reread', path)
  end, { buffer = number })
  quietly(function()
    api.nvim_buf_call(number, function()
      vim.bo.filetype = vim.filetype.match({ buf = number, filename = options.name }) or ''
    end)
  end)
  vim.bo[number].expandtab = not options.tabs
  vim.bo[number].shiftwidth, vim.bo[number].softtabstop = options.width, options.width
  vim.bo[number].modifiable = not options.read_only
  watch(path)
end

function _candide.show(path)
  shown = path ~= vim.NIL and path or nil
  settle()
end

function _candide.forget(path)
  local number = buffers[path] and buffers[path].number
  buffers[path] = nil
  if shown == path then
    shown = nil
  end
  settle()
  if number then
    paths[number] = nil
    quietly(function()
      api.nvim_buf_delete(number, { force = true })
    end)
  end
end

-- A change of the document's, made to the text Candide knew: `seen` changes of this generation.
function _candide.edit(path, generation, seen, first, first_byte, last, last_byte, lines)
  local buffer = buffers[path]
  local taken = buffer ~= nil and buffer.generation == generation and buffer.count == seen
  if taken then
    local modifiable = vim.bo[buffer.number].modifiable
    vim.bo[buffer.number].modifiable = true
    own = true
    taken = pcall(api.nvim_buf_set_text, buffer.number, first, first_byte, last, last_byte, lines)
    own = false
    vim.bo[buffer.number].modifiable = modifiable
  end
  tell('settled', path, generation, taken)
  state_soon()
end

-- The whole text again: what Candide knew was wrong, or `:e!` asked for it.
function _candide.reset(path, generation, lines)
  local buffer = buffers[path]
  if not buffer then
    return
  end
  buffer.generation, buffer.count = generation, 0
  local modifiable = vim.bo[buffer.number].modifiable
  vim.bo[buffer.number].modifiable = true
  api.nvim_buf_set_lines(buffer.number, 0, -1, false, lines)
  vim.bo[buffer.number].modifiable = modifiable
  watch(path)
  state_soon()
end

-- The one history of the text while Neovim has it: what Candide and its agents changed is in it too.
function _candide.history(step)
  local before = fn.undotree().seq_cur
  local ok, message = pcall(vim.cmd, 'silent ' .. step)
  if not ok or fn.undotree().seq_cur == before then
    tell('say', ok and 'Nothing to ' .. step or tostring(message))
  end
  state_soon()
end

-- What the editor shows: its first line, from 0, and how many.
function _candide.view(first, count)
  rows = count
  api.nvim_win_set_height(main, count)
  local line = api.nvim_win_get_cursor(main)[1]
  if line > first and line <= first + count then
    api.nvim_win_call(main, function()
      fn.winrestview({ topline = first + 1 })
    end)
  end
end

-- The user placed the caret, or selected with the mouse.
function _candide.place(number, path, generation, seen, anchor, caret)
  placed = number
  if path == shown and buffers[path].generation == generation and buffers[path].count == seen then
    local last = api.nvim_buf_line_count(0)
    local function go(place)
      local line = math.min(place[1] + 1, last)
      api.nvim_win_set_cursor(main, { line, math.min(place[2], #fn.getline(line)) })
    end
    if anchor[1] == caret[1] and anchor[2] == caret[2] then
      go(caret)
    else
      local forward = anchor[1] < caret[1] or (anchor[1] == caret[1] and anchor[2] < caret[2])
      go(forward and anchor or caret)
      api.nvim_feedkeys('v', 'nx', false)
      go(forward and caret or anchor)
      vim.cmd('normal! h')
      if not forward then
        vim.cmd('normal! o')
      end
    end
  end
  state_soon()
end

vim.o.hidden, vim.o.more, vim.o.modeline, vim.o.exrc = true, false, false, false
vim.o.ruler, vim.o.autowrite, vim.o.autowriteall, vim.o.laststatus, vim.o.showtabline = false, false, false, 0, 0
fn.chdir(project)
empty = api.nvim_create_buf(false, true)
main = api.nvim_get_current_win()
settle()
return fn.has('nvim-0.10') == 1
