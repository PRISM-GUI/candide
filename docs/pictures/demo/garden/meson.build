project('garden', 'cpp', version: '1.1', default_options: ['cpp_std=c++20', 'warning_level=2'])

garden_inc = include_directories('include')
garden = static_library('garden', 'src/bed.cpp', 'src/water.cpp', include_directories: garden_inc)
garden_dep = declare_dependency(link_with: garden, include_directories: garden_inc)

executable('season', 'src/main.cpp', dependencies: garden_dep)

foreach name : ['bed', 'water', 'plan']
  test(name, executable('test_' + name, 'tests/test_' + name + '.cpp', dependencies: garden_dep))
endforeach
