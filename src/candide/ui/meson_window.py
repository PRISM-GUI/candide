"""The Meson panel (options, targets, tests, wraps) and the popup that sets up a build folder."""

from __future__ import annotations

import functools

import prism

from candide.ui.meson_panel import RUN_ITEM, folder_summary, result_labels, target_labels, target_menu

BUILDTYPES = ["debug", "debugoptimized", "release", "plain"]
_MACHINE_FILES = [("Machine files", "*.ini *.txt"), ("All files", "*")]


class MesonSide:
    """Held by the window, `w`: its meson_* and setup_* fields."""

    def __init__(self, window):
        self.w = window
        self._shown_targets: tuple = ()  # as shown, for their right-click menu (row index -> target)
        self._buildtype = BUILDTYPES[0]
        window.meson_options_source.configure = self._configure_option
        window.meson_targets.observe_activate(window.meson_targets_source.activate)
        window.meson_tests.observe_activate(window.meson_tests_source.activate)
        window.meson_targets_menu.on_open(self._targets_menu_items)
        window.meson_targets_menu.on_choice(self._targets_menu_choice)
        window.setup_buildtype.observe(self._buildtype_changed)
        window.setup_add_native.observe(lambda _clicks: self._add_machine_files(window.setup_native))
        window.setup_add_cross.observe(lambda _clicks: self._add_machine_files(window.setup_cross))
        window.setup_template.observe(lambda _clicks: self._new_machine_file())
        window.setup_go.observe(lambda _clicks: self._submit_setup())
        window.setup_cancel.observe(lambda _clicks: setattr(window.setup_popup, "open", False))

    def build_panel(self, vb):
        vb.vstack(
            lambda: (
                vb.widget(self.w.meson_folder),
                vb.tabs(
                    self.w.meson_tabs,
                    [
                        (
                            "Options",
                            lambda vb: vb.table(self.w.meson_options, filter=True),
                        ),
                        (
                            "Targets",
                            lambda vb: vb.vstack(
                                lambda: (
                                    vb.tree(
                                        self.w.meson_targets, detail=False, filter=True
                                    ),
                                    vb.context_menu(self.w.meson_targets_menu),
                                )
                            ),
                        ),
                        (
                            "Tests",
                            lambda vb: vb.tree(
                                self.w.meson_tests, detail=False, filter=True
                            ),
                        ),
                        ("Wraps", self.w._wraps.build_tab),
                    ],
                ),
            )
        )

    def refresh(self) -> None:
        names = {info.name for info in self.w.core.commands.list()}
        model = (
            self.w.core.commands.run("meson.model") if "meson.model" in names else None
        )
        self.w.meson_folder.value = folder_summary(model)
        self.w.meson_options_source.show(model.options if model else ())
        self._shown_targets = model.targets if model else ()
        self.w.meson_targets_source.show(
            target_labels(model) if model else [],
            [
                functools.partial(
                    self.w._run_command,
                    "meson.build_target",
                    worker=self.w._builder,
                    target=t.name,
                )
                for t in (model.targets if model else ())
            ],
        )
        self.w.meson_tests_source.show(
            result_labels(model) if model else [],
            [
                functools.partial(
                    self.w._run_command,
                    "meson.test_one",
                    worker=self.w._builder,
                    name=t.name,
                )
                for t in (model.tests if model else ())
            ],
        )
        for handle in (self.w.meson_options, self.w.meson_targets, self.w.meson_tests):
            handle.refresh()
        self.w._wraps.refresh()
        if self.w._tests is not None:
            self.w._tests.meson_changed(model)

    def _configure_option(self, name: str, value: str) -> None:
        # Posted: the table is still inside its edit when it calls this.
        self.w._post(
            lambda: self.w._run_command(
                "meson.configure", worker=self.w._builder, name=name, value=value
            )
        )

    def _targets_menu_items(self) -> list[str] | None:
        return target_menu(self._shown_targets, self.w.meson_targets.selected)

    def _targets_menu_choice(self, label: str) -> None:
        row = self.w.meson_targets.selected
        if label == RUN_ITEM and row is not None:
            self.w._run_command(
                "run.target", worker=self.w._builder, target=self._shown_targets[row].name
            )

    def call(self, name: str):
        """A Meson query, or None when the project has no Meson plugin active."""
        if name not in {info.name for info in self.w.core.commands.list()}:
            self.w.status.value = "Not a Meson project"
            return None
        return self.w.core.commands.run(name)

    def model(self):
        return self.call("meson.model")

    def build_setup(self, vb):
        vb.vstack(
            lambda: (
                vb.widget(self.w.setup_title),
                vb.hstack(self.w.setup_name, self.w.setup_buildtype),
                vb.hstack(
                    self.w.setup_native_title, self.w.setup_add_native, self.w.setup_template
                ),
                vb.list(self.w.setup_native),
                vb.hstack(self.w.setup_cross_title, self.w.setup_add_cross),
                vb.list(self.w.setup_cross),
                vb.widget(self.w.setup_options),
                vb.hstack(self.w.setup_cancel, self.w.setup_go),
            )
        )

    def show_setup(self) -> None:
        self.w.setup_buildtype.value = BUILDTYPES[0]
        self.w.setup_name.value = f"build-{BUILDTYPES[0]}"
        self.w.setup_native.replace_all([])
        self.w.setup_cross.replace_all([])
        self.w.setup_options.value = ""
        self.w.setup_popup.open = True

    def _buildtype_changed(self, buildtype) -> None:
        # The name follows the build type until the user names the folder themselves.
        if buildtype and self.w.setup_name.value == f"build-{self._buildtype}":
            self.w.setup_name.value = f"build-{buildtype}"
        self._buildtype = buildtype or self._buildtype

    def _add_machine_files(self, files) -> None:
        def chosen(paths, error) -> None:
            if error:
                self.w.status.value = f"Cannot choose a file: {error}"
            for path in paths:
                files.push(path)

        prism.choose_files(
            chosen, kind="open_many", title="Machine files", filters=_MACHINE_FILES
        )

    def _new_machine_file(self) -> None:
        if "meson.machine_template" not in {
            info.name for info in self.w.core.commands.list()
        }:
            self.w.status.value = "Not a Meson project"
            return
        path = self.w.core.commands.run(
            "meson.machine_template", name=self.w.setup_name.value
        )
        self.w.setup_native.push(path)
        self.w._open(path)

    def _submit_setup(self) -> None:
        self.w.setup_popup.open = False
        self.w._run_command(
            "meson.setup",
            worker=self.w._builder,
            name=self.w.setup_name.value.strip(),
            buildtype=self.w.setup_buildtype.value or BUILDTYPES[0],
            native_files=self.w.setup_native.to_list(),
            cross_files=self.w.setup_cross.to_list(),
            options=self.w.setup_options.value.split(),
        )
