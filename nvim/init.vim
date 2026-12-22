set runtimepath^=~/.vim runtimepath+=~/.vim/after
let &packpath = &runtimepath

" Neovim's python3 provider (UltiSnips needs it). Use the venv that has pynvim
" installed. Only set when that venv exists, so nothing changes on a machine without it.
if filereadable(expand('~/.venvs/nvim/bin/python'))
  let g:python3_host_prog = expand('~/.venvs/nvim/bin/python')
endif

source ~/.vimrc
