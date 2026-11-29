project('meson_project', 'c')

app = executable('app', 'main.c')

py = import('python').find_installation('python3')
py.extension_module('_ext', 'ext.c', install: true)

test('basic', app)
