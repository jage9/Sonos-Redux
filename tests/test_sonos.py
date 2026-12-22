"""Small stdlib-only regression checks for the Sonos app module."""

from __future__ import annotations

import builtins
import importlib.util
import sys
import types
import unittest
from unittest.mock import Mock, patch
from pathlib import Path
from urllib.parse import parse_qs, urlparse


ROOT = Path(__file__).resolve().parents[1]


def _module(name, **attrs):
    module = types.ModuleType(name)
    module.__dict__.update(attrs)
    sys.modules[name] = module
    return module


def _install_nvda_stubs():
    builtins._ = lambda text: text
    builtins.ngettext = lambda singular, plural, count: singular if count == 1 else plural
    addon = _module("addonHandler", initTranslation=lambda: None)
    api = _module("api", getForegroundObject=lambda: None, getFocusObject=lambda: None, getFocusAncestors=lambda: [], copy_calls=[])
    def copy_to_clip(text, notify=False):
        api.copy_calls.append((text, notify))
        return True
    api.copyToClip = copy_to_clip

    class AppModule:
        processID = 1
        def getScript(self, gesture):
            return None
    _module("appModuleHandler", AppModule=AppModule)
    _module("comtypes", COMError=type("COMError", (Exception,), {}))
    roles = types.SimpleNamespace(LIST="list", LISTITEM="listitem", DATAITEM="dataitem", EDITABLETEXT="edit", DIALOG="dialog", SLIDER="slider", STATICTEXT="statictext", GRAPHIC="graphic", TOGGLEBUTTON="toggle", BUTTON="button", MENUITEM="menuitem", POPUPMENU="popupmenu", CHECKBOX="checkbox", COMBOBOX="combobox")
    states = types.SimpleNamespace(UNAVAILABLE="unavailable", PRESSED="pressed", CHECKED="checked", EDITABLE="editable", OFFSCREEN="offscreen")
    _module("controlTypes", Role=roles, State=states)

    _module("inputCore", manager=types.SimpleNamespace(isInputHelpActive=False))
    core = _module("core", calls=[])
    core.callLater = lambda delay, callback, *args, **kwargs: core.calls.append(
        (delay, callback, args, kwargs)
    )

    class KeyboardInputGesture:
        created = []
        def __init__(self, name):
            self.name, self.sent = name, False
        @classmethod
        def fromName(cls, name):
            gesture = cls(name)
            cls.created.append(gesture)
            return gesture
        def send(self):
            self.sent = True
    _module("keyboardHandler", KeyboardInputGesture=KeyboardInputGesture)

    no_op = lambda *args, **kwargs: None
    _module("logHandler", log=types.SimpleNamespace(debugWarning=no_op, exception=no_op))

    class UIA:
        def __init__(self, *args, UIAElement=None, **kwargs):
            self.UIAElement = UIAElement
            self.name = kwargs.get("name", "")
            self.role = kwargs.get("role")
            self.UIAAutomationId = kwargs.get("UIAAutomationId", "")
            self.states = kwargs.get("states", set())
            self.children = kwargs.get("children", [])
        def _get_name(self):
            return self.name
        def _get_value(self):
            return "fallback"
        def _get_description(self):
            return getattr(self, "rawDescription", "")
        def _get_keyboardShortcut(self):
            return getattr(self, "rawShortcut", "")
        def setFocus(self):
            self.focused = True
    _module("NVDAObjects")
    _module("NVDAObjects.UIA", UIA=UIA)

    def decorate(**metadata):
        def apply(function):
            function.__doc__ = metadata.get("description", "")
            function.scriptMetadata = metadata
            return function
        return apply
    _module(
        "scriptHandler",
        script=decorate,
        getLastScriptRepeatCount=lambda: 0,
    )

    class Handler:
        clientObject = None
        baseCacheRequest = object()
    _module(
        "UIAHandler",
        handler=Handler(),
        TreeScope_Descendants=4,
        TreeScope_Children=2,
        UIA_AutomationIdPropertyId=30011,
        UIA_SelectionItemIsSelectedPropertyId=30079,
        UIA_NamePropertyId=30005,
        UIA_ValueValuePropertyId=30045,
    )

    ui = _module("ui", messages=[])
    ui.message = lambda message: ui.messages.append(message)
    ui.browseableMessage = lambda message, **kwargs: ui.messages.append(message)
    return {name: sys.modules[name] for name in (
        "api", "controlTypes", "core", "keyboardHandler", "NVDAObjects.UIA",
        "UIAHandler", "ui",
    )}


def _load_sonos():
    modules = _install_nvda_stubs()
    spec = importlib.util.spec_from_file_location(
        "sonos_under_test", ROOT / "addon" / "appModules" / "sonos.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module, modules


sonos, nvda = _load_sonos()


class Pattern:
    def __init__(self, minimum, maximum, value, read_only=False):
        self.CurrentMinimum = minimum
        self.CurrentMaximum = maximum
        self.CurrentValue = value
        self.CurrentIsReadOnly = read_only
        self.set_values = []
    def SetValue(self, value):
        self.set_values.append(value)
        self.CurrentValue = value


class Walker:
    def __init__(self, result):
        self.result, self.calls, self.condition = result, [], None
    def GetFirstChildElementBuildCache(self, element, cache_request):
        self.calls.append((element, cache_request))
        return self.result


class Client:
    def __init__(self, element, result):
        self.element, self.conditions = element, []
        self.walker = Walker(result)
    def ElementFromHandle(self, handle):
        return self.element
    def CreatePropertyCondition(self, property_id, value):
        condition = (property_id, value)
        self.conditions.append(condition)
        return condition
    def CreateTreeWalker(self, condition):
        self.walker.condition = condition
        return self.walker


class SonosTests(unittest.TestCase):
    def test_percent_uses_nonzero_minimum_and_rejects_invalid_range(self):
        self.assertEqual(sonos._percent(Pattern(10, 30, 15)), 25)
        with self.assertRaises(sonos.ControlUnavailable):
            sonos._percent(Pattern(10, 10, 10))

    def test_find_uses_direct_child_lookup(self):
        found, element = object(), Mock()
        element.FindFirstBuildCache.return_value = found
        client = Client(element, found)
        nvda["UIAHandler"].handler.clientObject = client
        root = nvda["NVDAObjects.UIA"].UIA(UIAElement=element)

        result = sonos._find(root, "PART_Scrubber")

        self.assertIsInstance(result, nvda["NVDAObjects.UIA"].UIA)
        self.assertIs(result.UIAElement, found)
        self.assertEqual(client.conditions, [(30011, "PART_Scrubber")])
        element.FindFirstBuildCache.assert_called_once_with(
            nvda["UIAHandler"].TreeScope_Children,
            (30011, "PART_Scrubber"),
            nvda["UIAHandler"].handler.baseCacheRequest,
        )

    def test_group_music_rows_speak_text_after_album_art(self):
        app = sonos.AppModule()
        UIA = nvda["NVDAObjects.UIA"].UIA
        role = nvda["controlTypes"].Role
        model = "Sonos.Controller.Desktop.SCLib.ViewModel.ZoneGroupViewModel"
        row = UIA(role=role.LISTITEM, name=model)
        row.parent = UIA(UIAAutomationId="GroupsNowPlayingListView")
        classes = []
        app.chooseNVDAObjectOverlayClasses(row, classes)
        self.assertEqual(classes, [sonos.GroupMusicItem])
        row.parent = UIA(UIAAutomationId="itemsList")
        classes = []
        app.chooseNVDAObjectOverlayClasses(row, classes)
        self.assertEqual(classes, [])

        source = UIA(role=role.STATICTEXT, name="Radio")
        detail = UIA(role=role.STATICTEXT, name="Left Coast 70s")
        item = sonos.GroupMusicItem(name=model, children=[
            UIA(role=role.GRAPHIC, name="Cover"), source, detail,
        ])
        self.assertEqual(item._get_name(), "Radio Left Coast 70s")
        source.name, detail.name = "CH 88 - SiriusXM NFL Radio", ""
        self.assertEqual(item._get_name(), source.name)
        item.children = []
        self.assertEqual(item._get_name(), model)

    def test_shortcut_overlay_is_scoped_to_sonos_shortcut_items(self):
        app = sonos.AppModule()
        UIA = nvda["NVDAObjects.UIA"].UIA
        role = nvda["controlTypes"].Role.DATAITEM
        shortcut = UIA(role=role, name="Sonos.Controller.Desktop.Main.KeyboardShortcut.Copy")
        other = UIA(role=role, name="Other.DataItem")
        shortcut_classes, other_classes = [], []

        app.chooseNVDAObjectOverlayClasses(shortcut, shortcut_classes)
        app.chooseNVDAObjectOverlayClasses(other, other_classes)

        self.assertEqual(shortcut_classes, [sonos.ShortcutItem])
        self.assertEqual(other_classes, [])
        item = sonos.ShortcutItem(name="fallback")
        item.firstChild = types.SimpleNamespace(name="Play/Pause", next=types.SimpleNamespace(name="Space"))
        self.assertEqual(item._get_name(), "Play/Pause Space")
        item.firstChild = None
        self.assertEqual(item._get_name(), "fallback")

    def test_disabled_scrubber_reports_time_but_rejects_actions(self):
        app, pattern = sonos.AppModule(), Pattern(0, 403, 330, read_only=True)
        slider = types.SimpleNamespace(states={nvda["controlTypes"].State.UNAVAILABLE}, UIARangeValuePattern=pattern)
        app._root = lambda: object()
        app._scrubGesture = lambda gesture, action: app._run(action)
        nvda["ui"].messages.clear()
        with patch.object(sonos, "_find", return_value=slider):
            app.script_reportCurrent(None)
            app.script_reportRemaining(None)
            app.script_reportScrub(None)
            self.assertEqual(nvda["ui"].messages, ["5:30 elapsed", "1:13 remaining", "5:30 of 6:43, 82%"])
            for read_only in (True, False):
                pattern.CurrentIsReadOnly = read_only
                with self.assertRaises(sonos.NoTrackSlider):
                    app._seek(5)
                with self.assertRaises(sonos.NoTrackSlider):
                    app._loopContext()
            app.script_focusScrub(None)
            self.assertEqual(nvda["ui"].messages[-1], "No track slider")
            pattern.CurrentMaximum = 0
            with self.assertRaises(sonos.NoTrackSlider):
                app._scrubber(readOnly=True)
        self.assertEqual(pattern.set_values, [])

    def test_seek_clamps_in_both_directions(self):
        app, pattern = sonos.AppModule(), Pattern(0, 100, 2)
        app._scrubber = lambda: (object(), pattern)
        nvda["api"].getForegroundObject = lambda: types.SimpleNamespace(
            processID=app.processID, windowHandle=99
        )

        app._seek(-10)
        app._seek(200)

        self.assertEqual(pattern.set_values, [0, 100])

    def test_seek_does_not_write_read_only_or_nan_scrubber(self):
        for pattern in (Pattern(0, 100, 50, read_only=True), Pattern(0, float("nan"), 50)):
            app = sonos.AppModule()
            app._scrubber = lambda pattern=pattern: (object(), pattern)
            with self.assertRaises(sonos.ControlUnavailable):
                app._seek(5)
            self.assertEqual(pattern.set_values, [])

    def test_set_position_restores_focus_after_provider_focuses_scrubber(self):
        app, pattern = sonos.AppModule(), Pattern(0, 300, 12)
        app.processID = 1
        app._scrubber = lambda: (object(), pattern)
        original = nvda["NVDAObjects.UIA"].UIA(UIAAutomationId="title")
        original.processID = app.processID
        nvda["api"].getFocusObject = lambda: original
        focused = types.SimpleNamespace(
            CurrentProcessId=app.processID, CurrentAutomationId="PART_Scrubber"
        )
        client = types.SimpleNamespace(GetFocusedElement=lambda: focused)
        old_client = nvda["UIAHandler"].handler.clientObject
        nvda["UIAHandler"].handler.clientObject = client
        try:
            app._setPosition(pattern, 42, 99)
        finally:
            nvda["UIAHandler"].handler.clientObject = old_client

        self.assertTrue(original.focused)

    def test_rapid_seek_callbacks_only_report_latest_request(self):
        app, pattern = sonos.AppModule(), Pattern(0, 300, 12)
        app._scrubber = lambda **kwargs: (object(), pattern)
        root = types.SimpleNamespace(processID=app.processID, windowHandle=99)
        nvda["api"].getForegroundObject = lambda: root
        nvda["api"].getFocusObject = lambda: None
        nvda["core"].calls.clear()
        nvda["ui"].messages.clear()

        app._setPosition(pattern, 20, 99)
        app._setPosition(pattern, 30, 99)
        old_call, latest_call = nvda["core"].calls[-2:]
        latest_call[1](*latest_call[2], **latest_call[3])
        self.assertEqual(len(nvda["ui"].messages), 1)
        self.assertEqual("0:30", nvda["ui"].messages[0])
        app.script_reportScrub(None)
        self.assertEqual(nvda["ui"].messages[-1], "0:30 of 5:00, 10%")

        nvda["ui"].messages.clear()
        old_call[1](*old_call[2], **old_call[3])
        self.assertEqual(nvda["ui"].messages, [])

    def test_jump_dialog_transfers_edited_value_and_rejects_invalid_or_cancel(self):
        wx = types.ModuleType("wx")
        wx.ID_OK, wx.ID_CANCEL, wx.EVT_BUTTON = 1, 0, object()
        mode = {"typed": "1:44", "result": wx.ID_OK, "validate": True}

        class Event:
            def __init__(self):
                self.skipped = False
            def Skip(self):
                self.skipped = True

        class TextEntryDialog:
            def __init__(self, parent, message, title, value):
                self.value, self.edited, self.callback = value, mode["typed"], None
            def Bind(self, event, callback, id=None):
                self.callback = callback
            def TransferDataFromWindow(self):
                self.value = self.edited
                return True
            def GetValue(self):
                return self.value
            def Destroy(self):
                pass

        wx.TextEntryDialog = TextEntryDialog
        gui = types.ModuleType("gui")
        gui_message = types.ModuleType("gui.message")
        def display(dialog):
            if mode["validate"]:
                dialog.callback(Event())
            return mode["result"]
        gui_message.displayDialogAsModal = display
        sys.modules.update({"wx": wx, "gui": gui, "gui.message": gui_message})
        app = sonos.AppModule()
        jumps = []
        app._jumpTo = lambda *args, **kwargs: jumps.append((args, kwargs))
        nvda["core"].calls.clear()
        try:
            app._showJumpDialog(99, ("room", "track"), 300, 12)
            scheduled = nvda["core"].calls[-1]
            scheduled[1](*scheduled[2], **scheduled[3])
            self.assertEqual(jumps, [((104, 99, ("room", "track"), 300), {"relative": False})])
            for typed, expected in (("+30", 30), ("-0:45", -45), ("+1:20", 80), ("-1:02:30", -3750)):
                mode["typed"] = typed
                app._showJumpDialog(99, ("room", "track"), 300, 12)
                scheduled = nvda["core"].calls[-1]
                scheduled[1](*scheduled[2], **scheduled[3])
                self.assertEqual(jumps[-1], ((expected, 99, ("room", "track"), 300), {"relative": True}))

            mode.update(typed="1:60", result=wx.ID_OK, validate=True)
            nvda["core"].calls.clear()
            nvda["ui"].messages.clear()
            app._showJumpDialog(99, ("room", "track"), 300, 12)
            self.assertEqual(nvda["core"].calls, [])
            self.assertTrue(nvda["ui"].messages)

            mode.update(typed="1:44", result=wx.ID_CANCEL, validate=False)
            nvda["core"].calls.clear()
            app._showJumpDialog(99, ("room", "track"), 300, 12)
            self.assertEqual(nvda["core"].calls, [])
        finally:
            for name in ("wx", "gui", "gui.message"):
                sys.modules.pop(name, None)

    def test_parse_time_accepts_bounded_clock_forms(self):
        self.assertEqual(sonos._parse_time("90"), 90)
        self.assertEqual(sonos._parse_time("1:30"), 90)
        self.assertEqual(sonos._parse_time("1:02:30"), 3750)
        for text in ("", "-1", "text", "1:60", "1:2:3:4"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                sonos._parse_time(text)

    def test_jump_to_seeks_exact_position(self):
        app, pattern = sonos.AppModule(), Pattern(0, 300, 12)
        root = types.SimpleNamespace(processID=app.processID, windowHandle=99)
        app._root = lambda: root
        app._scrubber = lambda: (object(), pattern)
        app._trackInfo = lambda includeGroup=False: ("room", "track")
        nvda["core"].calls.clear()

        app._jumpTo(90, 99, ("room", "track"), 300)

        self.assertEqual(pattern.set_values, [90])

    def test_jump_to_refuses_a_changed_track(self):
        app, pattern = sonos.AppModule(), Pattern(0, 300, 12)
        root = types.SimpleNamespace(processID=app.processID, windowHandle=99)
        app._root = lambda: root
        app._scrubber = lambda: (object(), pattern)
        app._trackInfo = lambda includeGroup=False: ("room", "new track")
        nvda["ui"].messages.clear()

        app._jumpTo(90, 99, ("room", "old track"), 300)

        self.assertEqual(pattern.set_values, [])
        self.assertTrue(nvda["ui"].messages)
        app._trackInfo = lambda includeGroup=False: ("new room" if includeGroup else "room", "old track")
        app._jumpTo(90, 99, ("room", "old track"), 300)
        self.assertEqual(pattern.set_values, [])

    def test_set_volume_uses_selected_group_and_range(self):
        app = sonos.AppModule()
        root = types.SimpleNamespace(windowHandle=99)
        app._root = lambda: root
        app._groupInfo = lambda: "Office + 2"
        pattern = Pattern(10, 210, 40)
        app._transport = lambda identifier: types.SimpleNamespace(UIARangeValuePattern=pattern)
        nvda["core"].calls.clear()
        nvda["ui"].messages.clear()
        with patch.object(nvda["api"], "getFocusObject", return_value=None):
            app._setVolume(42, 99, "Office + 2", None)
        self.assertEqual(pattern.set_values, [94])
        self.assertEqual(nvda["core"].calls[-1][0], 250)
        app._setVolume(50, 99, "Other room", None)
        self.assertEqual(pattern.set_values, [94])
        self.assertEqual(nvda["ui"].messages[-1], "The speaker group changed. Open Set Volume again.")
        self.assertEqual(app.script_setVolume.scriptMetadata["gesture"], "kb:control+v")

    def test_set_volume_numeric_dialog_applies_value_and_honors_cancel(self):
        wx = types.ModuleType("wx")
        wx.ID_OK, wx.ID_CANCEL = 1, 0
        mode = {"typed": 42, "result": wx.ID_OK}
        shown = []

        class Dialog:
            def __init__(self, parent, message, prompt, title, value, minimum, maximum):
                shown.append((prompt, title, value, minimum, maximum))
            def GetValue(self):
                return mode["typed"]
            def Destroy(self):
                pass

        wx.NumberEntryDialog = Dialog
        gui_message = types.ModuleType("gui.message")
        gui_message.displayDialogAsModal = lambda dialog: mode["result"]
        app = sonos.AppModule()
        calls = []
        app._setVolume = lambda *args: calls.append(args)
        nvda["core"].calls.clear()
        with patch.dict(sys.modules, {"wx": wx, "gui.message": gui_message}):
            app._showVolumeDialog(99, "Office + 2", 14, None)
            scheduled = nvda["core"].calls[-1]
            scheduled[1](*scheduled[2], **scheduled[3])
            self.assertEqual(calls, [(42, 99, "Office + 2", None)])
            self.assertEqual(shown[-1], ("Volume for Office + 2:", "Set volume", 14, 0, 100))
            self.assertFalse(app._volumeDialogOpen)
            mode.update(typed=101)
            nvda["core"].calls.clear()
            app._showVolumeDialog(99, "Office + 2", 14, None)
            self.assertEqual(nvda["core"].calls, [])
            mode.update(typed=42, result=wx.ID_CANCEL)
            app._showVolumeDialog(99, "Office + 2", 14, None)
            self.assertEqual(nvda["core"].calls, [])

    def test_volume_fade_uses_elapsed_time_and_stops_on_context_change(self):
        app = sonos.AppModule()
        root = types.SimpleNamespace(windowHandle=99)
        app._root = lambda: root
        app._playbackState = lambda: "playing"
        app._clickPlayPause = lambda: None
        app._groupInfo = lambda: "Office + 2"
        app._scrubGesture = lambda gesture, action: action()
        pattern = Pattern(10, 210, 110)
        app._transport = lambda identifier: types.SimpleNamespace(UIARangeValuePattern=pattern)
        nvda["core"].calls.clear()
        nvda["ui"].messages.clear()

        def tick():
            scheduled = nvda["core"].calls.pop(0)
            scheduled[1](*scheduled[2], **scheduled[3])

        config = types.SimpleNamespace(conf={"sonos": {"fadeSeconds": 20}})
        with patch.dict(sys.modules, {"config": config}), \
             patch.object(sonos, "perf_counter", return_value=0) as clock, \
             patch.object(nvda["api"], "getForegroundObject", return_value=root), \
             patch.object(nvda["api"], "getFocusObject", return_value=None):
            app.script_fadeVolume(None)
            self.assertEqual(pattern.set_values, [])
            clock.return_value = 10
            tick()
            self.assertEqual(pattern.set_values, [60])
            clock.return_value = 20
            tick()
            self.assertEqual(pattern.set_values, [60, 10])
            self.assertEqual(len(nvda["core"].calls), 1)  # Pause confirmation follows the fade.
            nvda["core"].calls.clear()
            app.script_fadeVolume(None)
            app._groupInfo = lambda: "Bedroom"
            tick()
            self.assertEqual(pattern.set_values, [60, 10])
            self.assertEqual(nvda["core"].calls, [])
            app._groupInfo = lambda: "Office + 2"
            app.script_fadeVolume(None)
            root.windowHandle = 100
            tick()
            self.assertEqual(pattern.set_values, [60, 10])
            self.assertEqual(nvda["core"].calls, [])
            root.windowHandle = 99
            app.script_fadeVolume(None)
            app._volumeSequence += 1
            tick()
            self.assertEqual(nvda["core"].calls, [])
        self.assertEqual(app.script_fadeVolume.scriptMetadata["gesture"], "kb:control+shift+v")

    def test_fade_restores_only_after_confirmed_pause(self):
        for states, clicks, restores in (
            ([None, None, "paused", "paused"], 1, [50]),
            (["playing", "paused", "paused"], 0, [50]),
            (["playing"] * 30, 1, []),
            (["paused"], 0, []),
        ):
            with self.subTest(states=states[:3]):
                app = sonos.AppModule()
                root, pattern = types.SimpleNamespace(windowHandle=99), Pattern(0, 100, 50)
                app._root = lambda: root
                app._groupInfo = lambda: "Office"
                app._scrubGesture = lambda gesture, action: action()
                app._transport = lambda identifier: types.SimpleNamespace(UIARangeValuePattern=pattern)
                restored = []
                app._setVolume = lambda value, *args: restored.append(value)
                nvda["core"].calls.clear()
                clockValue = [0]
                config = types.SimpleNamespace(conf={"sonos": {"fadeSeconds": 1}})
                with patch.dict(sys.modules, {"config": config}), \
                     patch.object(sonos, "perf_counter", side_effect=lambda: clockValue[0]), \
                     patch.object(nvda["api"], "getForegroundObject", return_value=root), \
                     patch.object(nvda["api"], "getFocusObject", return_value=None), \
                     patch.object(app, "_playbackState", side_effect=states), \
                     patch.object(app, "_clickPlayPause") as click:
                    app.script_fadeVolume(None)
                    for _ in range(40):
                        if not nvda["core"].calls:
                            break
                        delay, callback, args, kwargs = nvda["core"].calls.pop(0)
                        clockValue[0] += delay / 1000
                        callback(*args, **kwargs)
                    self.assertFalse(nvda["core"].calls)
                    self.assertEqual(click.call_count, clicks)
                    self.assertEqual(restored, restores)
                if states[0] == "paused":
                    self.assertEqual(pattern.set_values, [])
                else:
                    self.assertEqual(pattern.CurrentValue, 0)

    def test_playback_icon_shapes_and_unknown_images(self):
        for size in (32, 44, 66, 100, 132):
            for shape, expected in (("bars", "playing"), ("triangle", "paused"), ("blank", None), ("block", None)):
                pixels = bytearray([40] * size * size * 3)
                for y in range(size):
                    for x in range(size):
                        u, v = x / size, y / size
                        lit = ((shape == "bars" and .31 <= v <= .69
                                and (.36 <= u <= .415 or .59 <= u <= .645))
                               or (shape == "triangle" and .26 <= v <= .74
                                   and .32 <= u <= .73 - abs(v - .5) * 1.7)
                               or shape == "block")
                        if lit:
                            offset = (y * size + x) * 3
                            pixels[offset:offset + 3] = bytes([240] * 3)
                with self.subTest(size=size, shape=shape):
                    self.assertEqual(sonos._playbackIconState(size, size, pixels), expected)
        self.assertIsNone(sonos._playbackIconState(66, 66, b""))

    def test_relative_jump_uses_live_position_and_clamps(self):
        app, pattern = sonos.AppModule(), Pattern(0, 300, 100)
        app._root = lambda: types.SimpleNamespace(windowHandle=99)
        app._scrubber = lambda: (None, pattern)
        app._trackInfo = lambda includeGroup=False: ("Office", "Song")
        with patch.object(nvda["api"], "getFocusObject", return_value=None):
            for offset, expected in ((30, 130), (-45, 85), (999, 300), (-999, 0)):
                app._jumpTo(offset, 99, ("Office", "Song"), 300, relative=True)
                self.assertEqual(pattern.CurrentValue, expected)

    def test_loop_commands_validate_bounds_repeat_and_continue_on_stop(self):
        app = sonos.AppModule()
        root, pattern = types.SimpleNamespace(windowHandle=99), Pattern(0, 300, 30)
        identity = (("Office", "Song - Artist"), 300)
        app._loopContext = lambda saved=None: (root, pattern, identity)
        app._scrubGesture = lambda gesture, action: action()
        writes = []
        app._setPosition = lambda p, target, window, report=True: writes.append((target, report))
        nvda["ui"].messages.clear()
        nvda["core"].calls.clear()
        app.script_setLoopStart(None)
        saved = app._loop
        app.script_setLoopEnd(None)
        self.assertIsNone(saved["end"])
        self.assertEqual(nvda["ui"].messages[-1], "Loop end must be after loop start")
        app.script_startLoop(None)
        self.assertEqual(writes, [])
        pattern.CurrentValue = 45
        app.script_setLoopEnd(None)
        app.script_reportLoop(None)
        self.assertEqual(nvda["ui"].messages[-1], "Loop start 0:30, end 0:45, duration 0:15")
        app.script_startLoop(None)
        self.assertTrue(saved["active"])
        self.assertEqual(writes, [(30, False)])
        with patch.object(nvda["api"], "getForegroundObject", return_value=root):
            app._watchLoop(saved)
        self.assertEqual(writes, [(30, False), (30, False)])
        app.script_stopLoop(None)
        self.assertFalse(saved["active"])
        self.assertEqual(writes, [(30, False), (30, False)])
        for key, command in enumerate((app.script_setLoopStart, app.script_setLoopEnd,
                                      app.script_startLoop, app.script_stopLoop, app.script_reportLoop), 5):
            self.assertEqual(command.scriptMetadata["gesture"], f"kb:alt+shift+f{key}")

    def test_loop_clears_on_track_change_and_never_seeks_in_background(self):
        app = sonos.AppModule()
        root, pattern = types.SimpleNamespace(windowHandle=99), Pattern(0, 300, 30)
        identity = (("Office", "First song"), 300)
        app._loopContext = lambda saved=None: (root, pattern, identity)
        app._scrubGesture = lambda gesture, action: action()
        app.script_setLoopStart(None)
        saved = app._loop
        saved.update(end=40, active=True)
        pattern.CurrentValue = 45
        with patch.object(app, "_setPosition") as seek, \
             patch.object(nvda["api"], "getForegroundObject", return_value=None):
            app._watchLoop(saved)
            seek.assert_not_called()
            self.assertFalse(saved["active"])
            self.assertIs(app._loop, saved)
            identity = (("Office", "Second song"), 300)
            app._watchLoop(saved)
            self.assertIsNone(app._loop)
            seek.assert_not_called()
        nvda["core"].calls.clear()
        app._watchLoop(saved)
        self.assertEqual(nvda["core"].calls, [])
        app.script_setLoopStart(None)
        identity = (("Office", "Third song"), 300)
        app.script_startLoop(None)
        self.assertIsNone(app._loop)
        self.assertEqual(nvda["ui"].messages[-1], "No loop bookmark")

    def test_format_seconds_is_readable_for_short_and_long_tracks(self):
        self.assertEqual(sonos._format_seconds(0), "0:00")
        self.assertEqual(sonos._format_seconds(65), "1:05")
        self.assertEqual(sonos._format_seconds(3661), "1:01:01")
        self.assertEqual(sonos._format_seconds(-1), "0:00")

    def test_toggle_uses_fixed_native_key_and_defers_state_report(self):
        app = sonos.AppModule()
        app._transport = lambda identifier: object()
        app._root = lambda: types.SimpleNamespace(windowHandle=77)
        keyboard = nvda["keyboardHandler"].KeyboardInputGesture
        keyboard.created.clear()
        nvda["core"].calls.clear()

        class RemappedGesture:
            mainKeyName = "q"
            def send(self):
                raise AssertionError("toggle must use its documented native key")

        app.script_toggleMute(RemappedGesture())

        self.assertEqual([gesture.name for gesture in keyboard.created], ["control+m"])
        self.assertTrue(keyboard.created[0].sent)
        self.assertEqual(nvda["core"].calls[-1][0], 250)

    def test_favorites_passes_native_key_speaks_and_skips_input_help_action(self):
        app = sonos.AppModule()
        keyboard = nvda["keyboardHandler"].KeyboardInputGesture
        keyboard.created.clear()
        nvda["ui"].messages.clear()
        gesture = types.SimpleNamespace(displayName="control+8")

        app.script_favorites(gesture)

        self.assertEqual([key.name for key in keyboard.created], ["control+8"])
        self.assertTrue(keyboard.created[0].sent)
        self.assertEqual(nvda["ui"].messages, ["Favorites"])

        keyboard.created.clear()
        nvda["ui"].messages.clear()
        sonos.inputCore.manager.isInputHelpActive = True
        try:
            app.script_favorites(gesture)
        finally:
            sonos.inputCore.manager.isInputHelpActive = False
        self.assertEqual(keyboard.created, [])
        self.assertEqual(nvda["ui"].messages, ["control+8: Favorites"])
        self.assertFalse(app.script_favorites.__doc__)
        self.assertTrue(app.script_favorites.scriptMetadata["bypassInputHelp"])

    def test_info_commands_work_with_remapped_gesture_and_copy_result(self):
        app = sonos.AppModule()
        app._trackInfo = lambda includeGroup=False, limit=3: ("Room - Artist - Title", "Artist - Title")
        gesture = types.SimpleNamespace(mainKeyName="q")
        ui = nvda["ui"]
        ui.messages.clear()
        sonos.getLastScriptRepeatCount = lambda: 0

        app.script_speakInfo(gesture)
        self.assertEqual(ui.messages, ["Room - Artist - Title"])
        ui.messages.clear()
        app.script_browseInfo(gesture)
        self.assertEqual(ui.messages, ["Room - Artist - Title"])

        nvda["api"].copy_calls.clear()
        sonos.getLastScriptRepeatCount = lambda: 1
        app.script_speakInfo(gesture)
        self.assertEqual(nvda["api"].copy_calls, [("Artist - Title", True)])

        def failed_copy(text, notify=False):
            nvda["api"].copy_calls.append((text, notify))
            return False
        original_copy = nvda["api"].copyToClip
        nvda["api"].copyToClip = failed_copy
        try:
            app.script_speakInfo(gesture)
        finally:
            nvda["api"].copyToClip = original_copy
            sonos.getLastScriptRepeatCount = lambda: 0
        self.assertEqual(nvda["api"].copy_calls[-1], ("Artist - Title", True))

    def test_youtube_query_escapes_track_text_and_skips_missing_track(self):
        app = sonos.AppModule()
        app._trackInfo = lambda includeGroup=False: ("", "Artist & Title/#")
        opened, original_open = [], sonos.webbrowser.open_new_tab
        sonos.webbrowser.open_new_tab = opened.append
        try:
            app.script_openInYoutube(types.SimpleNamespace(mainKeyName="q"))
        finally:
            sonos.webbrowser.open_new_tab = original_open

        query = parse_qs(urlparse(opened[0]).query)
        self.assertEqual(query["search_query"], ["Artist & Title/#"])

        app._trackInfo = lambda includeGroup=False: ("", "")
        opened.clear()
        sonos.webbrowser.open_new_tab = opened.append
        try:
            app.script_openInYoutube(types.SimpleNamespace(mainKeyName="q"))
        finally:
            sonos.webbrowser.open_new_tab = original_open
        self.assertEqual(opened, [])

    def test_metadata_uses_ids_and_ignores_decorations_truncated_text_and_next(self):
        rows = [
            ("headerParens_1", "(Office"), ("headerParens2_1", " + 2)"),
            ("PART_Header", "Song [19/50]"), ("newDecoration", "unrelated"),
            ("PART_MetadataProperty", "Video"), ("PART_TruncatedMetadataProperty", "Vid..."),
            ("PART_Header", "Artist"), ("PART_MetadataProperty", "India.Arie"),
            ("PART_Header", "Album"), ("PART_MetadataProperty", "Acoustic Soul"),
            ("PART_Header", "Next"), ("PART_MetadataProperty", "Another track"),
        ]
        nodes = [types.SimpleNamespace(CachedAutomationId=identifier, CachedName=name)
                 for identifier, name in rows if identifier in ("PART_Header", "PART_MetadataProperty")]
        class MetadataWalker:
            def GetFirstChildElementBuildCache(self, element, cache):
                return nodes[0]
            def GetNextSiblingElementBuildCache(self, element, cache):
                index = nodes.index(element) + 1
                return nodes[index] if index < len(nodes) else None
        client = types.SimpleNamespace(
            CreatePropertyCondition=lambda prop, value: value,
            CreateOrCondition=lambda first, second: (first, second),
            CreateTreeWalker=lambda condition: MetadataWalker(),
        )
        app = sonos.AppModule()
        root = object()
        app._root = lambda: root
        original_find = sonos._find
        original_client = nvda["UIAHandler"].handler.clientObject
        nvda["UIAHandler"].handler.clientObject = client
        sonos._find = lambda root, identifier, **kwargs: types.SimpleNamespace(
            UIAElement=object(), name=dict(rows).get(identifier, ""))
        try:
            info, track = app._trackInfo()
            self.assertEqual(app._trackInfo(includeGroup=True)[0], "Office + 2\n" + info)
            nvda["ui"].messages.clear()
            app._groupMembers = lambda: "Office, Bedroom, Lounge"
            app.script_reportGroup(None)
            self.assertEqual(nvda["ui"].messages, ["Group Office + 2 (Office, Bedroom, Lounge)"])
            app.script_reportNext(None)
            self.assertEqual(nvda["ui"].messages[-1], "Next Another track")
            self.assertIn("Next: Another track", app._trackInfo(limit=4)[0])
            nodes[-2].CachedName = "SiriusXM"
            nodes[-1].CachedName = "CH 53 - Diplo's Revolution"
            self.assertIn("SiriusXM: CH 53 - Diplo's Revolution", app._trackInfo(limit=4)[0])
            app.script_reportNext(None)
            self.assertEqual(nvda["ui"].messages[-1], "SiriusXM CH 53 - Diplo's Revolution")
            nodes[-1].CachedName = ""
            app.script_reportNext(None)
            self.assertEqual(nvda["ui"].messages[-1], "No channel information is available.")
            del nodes[6:]
            app.script_reportNext(None)
            self.assertEqual(nvda["ui"].messages[-1], "No next track information is available.")
        finally:
            sonos._find = original_find
            nvda["UIAHandler"].handler.clientObject = original_client
        self.assertEqual(info, "Song [19/50]: Video\nArtist: India.Arie\nAlbum: Acoustic Soul")
        self.assertEqual(track, "Video - India.Arie")

    def test_station_information_drives_track_changes(self):
        app = sonos.AppModule()
        fields = [("Station", "The Plague"), ("On Now", ""), ("Information", "LL Cool J - Around The Way Girl")]
        with patch.object(sonos, "_find"), patch.object(app, "_metadataFields", return_value=fields):
            self.assertEqual(app._trackInfo(root=object())[1], "LL Cool J - Around The Way Girl")
            fields[2] = ("Information", "Next artist - Next song")
            self.assertEqual(app._trackInfo(root=object())[1], "Next artist - Next song")
            fields[0] = ("Song", "Song without an artist")
            self.assertIsNone(sonos._radioSong(fields))

    def test_sleep_timer_reports_off_or_displayed_time(self):
        app = sonos.AppModule()
        app._root = lambda: object()
        nvda["ui"].messages.clear()
        root, panel = object(), object()
        app._root = lambda: root
        label = ["Sleep Timer"]
        def find(parent, identifier):
            if identifier == "browsePanel":
                self.assertIs(parent, root)
                return panel
            self.assertIs(parent, panel)
            self.assertEqual(identifier, "sleepTimerButton_1")
            return types.SimpleNamespace(name=label[0])
        with patch.object(sonos, "_find", side_effect=find):
            app.script_reportSleepTimer(None)
            label[0] = "Sleep Timer (04:22)"
            app.script_reportSleepTimer(None)
        self.assertEqual(nvda["ui"].messages, ["Sleep timer off", "Sleep timer 04:22"])
        self.assertEqual(app.script_reportSleepTimer.scriptMetadata["gesture"], "kb:alt+shift+s")
        self.assertEqual(app.script_toggleTrackAnnouncements.scriptMetadata["gesture"], "kb:alt+shift+k")

    def test_shift_commands_pass_through_edits_and_other_windows(self):
        app = sonos.AppModule()
        root = types.SimpleNamespace(role="window", processID=1)
        focus = types.SimpleNamespace(role="button", states=set())
        app._root = lambda: root
        nvda["api"].getFocusObject = lambda: focus
        original_find = sonos._find
        calls = []
        gesture = types.SimpleNamespace(send=lambda: calls.append("native"))
        app._seek = lambda seconds: calls.append(seconds)
        sonos._find = lambda *args, **kwargs: object()
        try:
            config = types.ModuleType("config")
            config.conf = {"sonos": {"seekSeconds": 5}}
            with patch.dict(sys.modules, config=config):
                app.script_adjustScrubBackward(gesture)
                app.script_adjustScrubForward(gesture)
                self.assertEqual(calls, [-5, 5])
                for role, states, root_role in (("edit", set(), "window"), ("button", {"editable"}, "window"), ("button", set(), "dialog")):
                    focus.role, focus.states, root.role = role, states, root_role
                    for command in (app.script_adjustScrubBackward, app.script_adjustScrubForward, app.script_focusScrub):
                        command(gesture)
                        self.assertEqual(calls[-1], "native")
                root.role = "window"
                def missing(*args, **kwargs):
                    raise sonos.ControlUnavailable()
                sonos._find = missing
                app.script_adjustScrubForward(gesture)
                self.assertEqual(calls[-1], "native")
        finally:
            sonos._find = original_find
            nvda["api"].getFocusObject = lambda: None

    def test_direct_child_lookup_does_not_walk_descendants(self):
        client, element, found = Mock(), Mock(), object()
        element.FindFirstBuildCache.return_value = found
        root = sonos.UIA(UIAElement=element)
        with patch.object(sonos.UIAHandler.handler, "clientObject", client):
            result = sonos._find(root, "browsePanel")
            self.assertIs(result.UIAElement, found)
            element.FindFirstBuildCache.assert_called_once_with(2, client.CreatePropertyCondition.return_value,
                                                               sonos.UIAHandler.handler.baseCacheRequest)
            client.CreateTreeWalker.assert_not_called()
            element.FindFirstBuildCache.return_value = None
            with self.assertRaises(sonos.ControlUnavailable):
                sonos._find(root, "browsePanel")

    def test_browse_typing_is_scoped_to_browse_list(self):
        app = sonos.AppModule()
        panel = types.SimpleNamespace(UIAAutomationId="browsePanel")
        listing = types.SimpleNamespace(UIAAutomationId="itemsList", role="list")
        item = types.SimpleNamespace(role="listitem")
        gesture = nvda["keyboardHandler"].KeyboardInputGesture("b")
        gesture.isCharacter, gesture.mainKeyName = True, "b"
        with patch.object(sonos.api, "getFocusObject", return_value=item), \
             patch.object(sonos.api, "getFocusAncestors", return_value=[panel, listing]):
            self.assertEqual(app.getScript(gesture), app.script_browsePrefix)
            gesture.isCharacter = False
            self.assertIsNone(app.getScript(gesture))
            gesture.isCharacter = True
            panel.UIAAutomationId = "queuePanel"
            self.assertIsNone(app.getScript(gesture))
            panel.UIAAutomationId = "browsePanel"
            item.role = "edit"
            self.assertIsNone(app.getScript(gesture))

    def test_browse_prefix_cycles_extends_wraps_and_times_out(self):
        app = sonos.AppModule()
        selected = [0]
        names = ["Alpha", "Beta", "Bravo", "Charlie"]
        rows = []
        for index, name in enumerate(names):
            row = Mock(CachedName=name)
            row.GetCachedPropertyValue.side_effect = lambda prop, i=index: selected[0] == i
            row.SetFocus.side_effect = lambda i=index: selected.__setitem__(0, i)
            rows.append(row)
        items = Mock(Length=len(rows))
        items.GetElement.side_effect = rows.__getitem__
        listing = Mock()
        listing.UIAElement.FindAllBuildCache.return_value = items
        listing.UIAElement.GetCurrentPattern.return_value = None
        app._browseList = lambda: listing
        constants = dict(UIA_SelectionItemIsSelectedPropertyId=1, UIA_ControlTypePropertyId=2,
                         UIA_ListItemControlTypeId=3, UIA_ScrollItemPatternId=4, UIA_ScrollPatternId=6,
                         IUIAutomationScrollItemPattern=object(), UIA_SelectionItemPatternId=5,
                         IUIAutomationSelectionItemPattern=object())
        with patch.multiple(sonos.UIAHandler, create=True, **constants), \
             patch.object(sonos.UIAHandler.handler, "baseCacheRequest", Mock()), \
             patch.object(sonos.UIAHandler.handler, "clientObject", Mock()), \
             patch.object(sonos, "perf_counter", side_effect=[10, 10.2, 10.4, 12, 12.2, 14]):
            messages = list(nvda["ui"].messages)
            for letter, expected in [("b",1), ("r",2), ("a",2), ("b",1), ("b",2), ("z",2)]:
                app.script_browsePrefix(types.SimpleNamespace(mainKeyName=letter))
                self.assertEqual(selected[0], expected)
            self.assertEqual(nvda["ui"].messages, messages)

    def test_repeated_letter_searches_later_pages_before_wrapping(self):
        app = sonos.AppModule()
        selected = [0]
        rows = []
        for i, name in enumerate(("Sonos Music", "Sonos Favorites", "SiriusXM", "Spotify")):
            row = Mock(CachedName=name)
            row.GetRuntimeId.return_value = [i]
            row.GetCachedPropertyValue.side_effect = lambda prop, i=i: selected[0] == i
            row.SetFocus.side_effect = lambda i=i: selected.__setitem__(0, i)
            rows.append(row)
        listing = Mock()
        scroll = Mock(CurrentVerticallyScrollable=True, CurrentVerticalScrollPercent=0)
        listing.UIAElement.GetCurrentPattern.return_value.QueryInterface.return_value = scroll
        scroll.Scroll.side_effect = lambda *args: setattr(scroll, "CurrentVerticalScrollPercent", 100)
        scroll.SetScrollPercent.side_effect = lambda horizontal, vertical: setattr(scroll, "CurrentVerticalScrollPercent", vertical)
        app._browseList = lambda: listing
        # Later pages overlap earlier rows, as Sonos's realized item cache does.
        app._browseRows = lambda listing: rows[:2] if scroll.CurrentVerticalScrollPercent == 0 else rows
        constants = dict(UIA_SelectionItemIsSelectedPropertyId=1, UIA_ScrollPatternId=2,
                         IUIAutomationScrollPattern=object(), UIA_ScrollItemPatternId=3,
                         IUIAutomationScrollItemPattern=object(), UIA_SelectionItemPatternId=4,
                         IUIAutomationSelectionItemPattern=object(), ScrollAmount_NoAmount=2,
                         ScrollAmount_LargeIncrement=3)
        with patch.multiple(sonos.UIAHandler, create=True, **constants), \
             patch.object(sonos, "perf_counter", return_value=10):
            gesture = types.SimpleNamespace(mainKeyName="s")
            app.script_browsePrefix(gesture)
            self.assertEqual(selected[0], 1)
            app.script_browsePrefix(gesture)
            self.assertEqual(selected[0], 1)  # No premature return to Sonos Music.
            app._scanBrowsePage(app._browseScan, readPage=True)
            self.assertEqual(selected[0], 2)
            app.script_browsePrefix(gesture)
            self.assertEqual(selected[0], 3)
            app.script_browsePrefix(gesture)
            self.assertEqual(selected[0], 3)
            app._scanBrowsePage(app._browseScan, readPage=True)
            self.assertEqual(selected[0], 0)

    def test_browse_scroll_speech_is_scoped_and_clears_for_normal_navigation(self):
        app = sonos.AppModule()
        listing = object()
        other = object()
        handler = Mock()
        app._browseQuietList = listing
        app.event_focusEntered(listing, handler)
        app.event_gainFocus(listing, handler)
        handler.assert_not_called()
        app.event_gainFocus(other, handler)
        handler.assert_called_once_with()
        self.assertIsNone(app._browseQuietList)
        app._browseQuietList = listing
        app.getScript(object())
        self.assertIsNone(app._browseQuietList)
        app.event_gainFocus(listing, handler)
        self.assertEqual(handler.call_count, 2)
        app._browseQuietList = listing
        app.event_appModule_loseFocus()
        self.assertIsNone(app._browseQuietList)

    def test_browse_fallback_pages_matches_restores_and_cancels(self):
        app = sonos.AppModule()
        listing = object()
        app._browseList = lambda: listing
        row = Mock()
        row.GetRuntimeId.return_value = [1]
        app._browseRows = Mock(return_value=[row])
        app._selectBrowseMatch = Mock(return_value=False)
        scroll = Mock(CurrentVerticalScrollPercent=0)
        scan = dict(listing=listing, prefix="z", scroll=scroll, start=0, wrapped=False, seen=set(), deadline=100)
        app._browseScan = scan
        with patch.object(sonos, "perf_counter", return_value=10), \
             patch.multiple(sonos.UIAHandler, create=True, ScrollAmount_NoAmount=2, ScrollAmount_LargeIncrement=3):
            app._scanBrowsePage(scan)
            scroll.Scroll.assert_called_once_with(2, 3)
            app._selectBrowseMatch.assert_not_called()
            scroll.CurrentVerticalScrollPercent = 50
            app._selectBrowseMatch.return_value = True
            app._scanBrowsePage(scan, readPage=True)
            self.assertIsNone(app._browseScan)
            scroll.SetScrollPercent.assert_not_called()
            app._browseScan = scan
            app._selectBrowseMatch.return_value = False
            scroll.CurrentVerticalScrollPercent = 100
            app._scanBrowsePage(scan, readPage=True)
            scroll.SetScrollPercent.assert_called_with(-1, 0)
            self.assertTrue(scan["wrapped"])
            scroll.CurrentVerticalScrollPercent = 0
            app._scanBrowsePage(scan, readPage=True)
            self.assertIsNone(app._browseScan)
            app._browseScan = scan
            scan["wrapped"], scan["deadline"] = False, 9
            app._scanBrowsePage(scan, readPage=True)
            self.assertIsNone(app._browseScan)
            scroll.reset_mock()
            app._scanBrowsePage(scan, readPage=True)
            scroll.Scroll.assert_not_called()
            scroll.SetScrollPercent.assert_not_called()

    def test_button_commands_activate_through_shared_guard(self):
        app = sonos.AppModule()
        root = types.SimpleNamespace(role="window", processID=1, windowHandle=42)
        focus = types.SimpleNamespace(role="button", states=set())
        nvda["api"].getFocusObject = lambda: focus
        app._root = lambda: root
        original_find = sonos._find
        calls = []
        gesture = types.SimpleNamespace(send=lambda: calls.append("native"))
        buttons = {
            "Button_1": types.SimpleNamespace(states=set(), doAction=lambda: calls.append("info")),
            "alarmsButton_1": types.SimpleNamespace(states=set(), doAction=lambda: calls.append("alarms")),
            "sleepTimerButton_1": types.SimpleNamespace(name="Sleep Timer", states=set(), doAction=lambda: calls.append("sleep")),
        }
        panels = {"nowPlayingPanel": object(), "browsePanel": object()}
        def find(parent, identifier, **kwargs):
            if identifier == "transportBar":
                return object()
            if identifier in panels:
                self.assertIs(parent, root)
                return panels[identifier]
            self.assertIs(parent, panels["nowPlayingPanel" if identifier == "Button_1" else "browsePanel"])
            return buttons[identifier]
        sonos._find = find
        try:
            app.script_openInfoOptions(gesture)
            app.script_openAlarms(gesture)
            app.script_openSleepTimer(gesture)
            self.assertEqual(calls, ["info", "alarms", "sleep"])
            self.assertEqual(app.script_openSleepTimer.scriptMetadata["gesture"], "kb:control+s")
            self.assertEqual(nvda["ui"].messages[-1], "Sleep Timer")
            buttons["sleepTimerButton_1"].name = "Schlaf-Timer (0:30)"
            app.script_openSleepTimer(gesture)
            self.assertEqual(nvda["ui"].messages[-1], "Schlaf-Timer (0:30)")

            for role, states, root_role in (("edit", set(), "window"), ("button", {"editable"}, "window"), ("button", set(), "dialog")):
                focus.role, focus.states, root.role = role, states, root_role
                app.script_openInfoOptions(gesture)
                app.script_openAlarms(gesture)
                app.script_openSleepTimer(gesture)
                self.assertEqual(calls[-3:], ["native", "native", "native"])

            focus.role, focus.states, root.role = "button", set(), "window"
            for state in ("unavailable", "offscreen"):
                buttons["Button_1"].states = {state}
                buttons["alarmsButton_1"].states = {state}
                buttons["sleepTimerButton_1"].states = {state}
                before = len(calls)
                app.script_openInfoOptions(gesture)
                app.script_openAlarms(gesture)
                app.script_openSleepTimer(gesture)
                self.assertEqual(calls[before:], [])
                self.assertEqual(nvda["ui"].messages[-1], "This control is unavailable in the current Sonos view.")

            def missing_transport(parent, identifier, **kwargs):
                if identifier == "transportBar":
                    raise sonos.ControlUnavailable(identifier)
                return find(parent, identifier, **kwargs)
            sonos._find = missing_transport
            app.script_openInfoOptions(gesture)
            app.script_openAlarms(gesture)
            app.script_openSleepTimer(gesture)
            self.assertEqual(calls[-3:], ["native", "native", "native"])
        finally:
            sonos._find = original_find
            nvda["api"].getFocusObject = lambda: None

    def test_main_commands_block_dialog_and_popup_focus_with_main_foreground(self):
        app = sonos.AppModule()
        root = types.SimpleNamespace(role="window", windowHandle=42)
        button = types.SimpleNamespace(role="button", states=set())
        gesture, action = Mock(), Mock()
        app._root = lambda: root
        with patch.object(sonos.api, "getFocusObject", return_value=button), \
             patch.object(sonos, "_find", return_value=object()):
            for ancestor in (
                types.SimpleNamespace(role="dialog"),
                types.SimpleNamespace(role="popupmenu"),
                types.SimpleNamespace(role="list", UIAAutomationId="mainListBox"),
            ):
                with patch.object(sonos.api, "getFocusAncestors", return_value=[root, ancestor]):
                    app._scrubGesture(gesture, action)
                    action.assert_not_called()
                    gesture.send.assert_called_once_with()
                    gesture.reset_mock()
                    app._scrubGesture(gesture, action, allowDialogs=True)
                    action.assert_called_once_with()
                    action.reset_mock()
            with patch.object(sonos.api, "getFocusObject", return_value=types.SimpleNamespace(role="dialog", states=set())):
                app._scrubGesture(gesture, action)
                action.assert_not_called()
            with patch.object(sonos.api, "getFocusAncestors", return_value=[root]):
                app._scrubGesture(gesture, action)
                action.assert_called_once_with()

    def test_eq_repeated_focus_only_suppresses_consecutive_same_menu(self):
        app = sonos.AppModule()
        menu = types.SimpleNamespace(_sonosEQMenu=True)
        handler = Mock()
        app.event_gainFocus(menu, handler)
        app.event_gainFocus(menu, handler)
        self.assertEqual(handler.call_count, 1)
        app.event_gainFocus(object(), handler)
        app.event_gainFocus(menu, handler)
        self.assertEqual(handler.call_count, 3)

    def test_dialog_return_uses_focus_events_not_foreground_dialog(self):
        app = sonos.AppModule()
        original = Mock(states=set())
        root = types.SimpleNamespace(windowHandle=42)
        app._root = lambda: root
        app._activateButton = Mock()
        for button in ("alarmsButton_1", "sleepTimerButton_1", "saveButton_1", "clearButton_1", "equalizerMenuButton"):
            with patch.object(sonos.api, "getFocusObject", return_value=original):
                app._openReturningFocus(button)
            returned = types.SimpleNamespace(windowHandle=42, UIAAutomationId=button, role="button")
            nvda["core"].calls.clear()
            app.event_gainFocus(returned, Mock())
            self.assertFalse(nvda["core"].calls)
            if button != "sleepTimerButton_1":
                app.event_gainFocus(types.SimpleNamespace(role="dialog", windowHandle=99), Mock())
            else:
                app.event_focusEntered(types.SimpleNamespace(UIAAutomationId="mainListBox", windowHandle=42), Mock())
            app.event_gainFocus(returned, Mock())
            _, callback, args, kwargs = nvda["core"].calls[-1]
            with patch.object(sonos.api, "getForegroundObject", return_value=root), \
                 patch.object(sonos.api, "getFocusObject", return_value=returned):
                callback(*args, **kwargs)
                original.setFocus.assert_called_once_with()
                original.setFocus.reset_mock()
                with patch.object(sonos.api, "getForegroundObject", return_value=types.SimpleNamespace(windowHandle=88)):
                    callback(*args, **kwargs)
                original.setFocus.assert_not_called()
            self.assertIsNone(app._dialogReturn)

    def test_eq_menu_label_uses_speaker_marker(self):
        app = sonos.AppModule()
        element = Mock()
        menu = sonos.UIA(role="popupmenu", UIAElement=element)
        client = Mock()
        with patch.object(sonos.UIAHandler, "handler", types.SimpleNamespace(
            clientObject=client, baseCacheRequest=object()), create=True):
            app.event_NVDAObject_init(menu)
            self.assertEqual(menu.name, "EQ")
            client.CreatePropertyCondition.assert_called_once_with(
                sonos.UIAHandler.UIA_NamePropertyId,
                "Sonos.Controller.Desktop.SCLib.ViewModel.ZonePlayerViewModel")
            element.FindFirstBuildCache.return_value = None
            menu.name = ""
            app.event_NVDAObject_init(menu)
            self.assertEqual(menu.name, "")

    def test_pause_all_uses_shared_guard_and_direct_path(self):
        app = sonos.AppModule()
        app._scrubGesture = Mock()
        app._activateButton = Mock()
        gesture = object()
        app.script_pauseAll(gesture)
        self.assertEqual(app.script_pauseAll.scriptMetadata["gesture"], "kb:control+shift+p")
        self.assertEqual(app._scrubGesture.call_args.kwargs, {"allowDialogs": True})
        passed, action = app._scrubGesture.call_args.args
        self.assertIs(passed, gesture)
        action()
        app._activateButton.assert_called_once_with("pauseAllButton_1", "zonesPanel")

    def test_music_eq_uses_direct_path_and_shared_guard(self):
        app = sonos.AppModule()
        gesture = object()
        app._scrubGesture = Mock()
        app._openReturningFocus = Mock()
        app.script_openMusicEQ(gesture)
        self.assertEqual(app.script_openMusicEQ.scriptMetadata["gesture"], "kb:control+o")
        sentGesture, action = app._scrubGesture.call_args.args
        self.assertIs(sentGesture, gesture)
        action()
        app._openReturningFocus.assert_called_once_with("equalizerMenuButton", "transportBar")

    def test_info_command_focuses_options_after_opening_without_stealing_focus(self):
        app = sonos.AppModule()
        root = types.SimpleNamespace(windowHandle=42)
        panel = object()
        options = Mock(states=set())
        app._root = lambda: root
        app._scrubGesture = lambda gesture, action: action()
        app._activateButton = Mock()
        def find(parent, identifier):
            self.assertIs(parent, root if identifier == "browsePanel" else panel)
            self.assertIn(identifier, ("browsePanel", "itemsList"))
            return panel if identifier == "browsePanel" else options
        with patch.object(sonos, "_find", side_effect=find), \
             patch.object(sonos.api, "getForegroundObject", return_value=root):
            nvda["core"].calls.clear()
            app.script_openInfoOptions(None)
            app._activateButton.assert_called_once_with("Button_1", "nowPlayingPanel")
            options.setFocus.assert_not_called()
            delay, callback, args, kwargs = nvda["core"].calls[-1]
            self.assertEqual(delay, 0)
            callback(*args, **kwargs)
            options.setFocus.assert_called_once_with()
            options.setFocus.reset_mock()
            root.windowHandle = 99
            callback(*args, **kwargs)
            options.setFocus.assert_not_called()
            root.windowHandle = 42
            options.states = {"offscreen"}
            callback(*args, **kwargs)
            options.setFocus.assert_not_called()

    def test_slider_overlay_formats_time_and_leaves_other_sliders_alone(self):
        app = sonos.AppModule()
        slider = sonos.Scrubber(role="slider", UIAAutomationId="PART_Scrubber")
        slider.UIARangeValue = 164
        self.assertEqual(slider._get_value(), "2:44")
        slider.UIARangeValue = None
        self.assertEqual(slider._get_value(), "fallback")
        for identifier, expected in (("PART_Scrubber", [sonos.Scrubber]), ("PART_VolumeSlider", [])):
            slider.UIAAutomationId = identifier
            classes = []
            app.chooseNVDAObjectOverlayClasses(slider, classes)
            self.assertEqual(classes, expected)
        app._scrubber = lambda **kwargs: (object(), Pattern(0, 100, 41))
        nvda["ui"].messages.clear()
        app.script_reportCurrent(None)
        app.script_reportRemaining(None)
        self.assertEqual(nvda["ui"].messages, ["0:41 elapsed", "0:59 remaining"])

    def test_native_toggle_help_describes_without_sending_or_querying_sonos(self):
        app = sonos.AppModule()
        keyboard = nvda["keyboardHandler"].KeyboardInputGesture
        keyboard.created.clear()
        nvda["ui"].messages.clear()
        sonos.inputCore.manager.isInputHelpActive = True
        try:
            for name in ("Mute", "Repeat", "Shuffle", "Crossfade"):
                command = getattr(app, "script_toggle" + name)
                self.assertFalse(command.__doc__)
                self.assertTrue(command.scriptMetadata["bypassInputHelp"])
                command(types.SimpleNamespace(displayName="control+key"))
            self.assertEqual(keyboard.created, [])
            self.assertEqual(len(nvda["ui"].messages), 4)
            self.assertIn("Toggle mute", nvda["ui"].messages[0])
        finally:
            sonos.inputCore.manager.isInputHelpActive = False

    def test_group_navigation_announces_changes_and_ignores_stale_requests(self):
        app = sonos.AppModule()
        root = types.SimpleNamespace(windowHandle=99)
        app._root = lambda: root
        nvda["api"].getForegroundObject = lambda: root
        group = ["Office"]
        app._groupInfo = lambda: group[0]
        keyboard = nvda["keyboardHandler"].KeyboardInputGesture
        keyboard.created.clear()
        nvda["core"].calls.clear()
        nvda["ui"].messages.clear()
        app.script_previousGroup(None)
        old = nvda["core"].calls[-1]
        app.script_nextGroup(None)
        latest = nvda["core"].calls[-1]
        self.assertEqual([key.name for key in keyboard.created], ["control+,", "control+."])
        self.assertTrue(all(key.sent for key in keyboard.created))
        group[0] = "Kitchen"
        old[1](*old[2])
        self.assertEqual(nvda["ui"].messages, [])
        self.assertEqual(latest[0], 75)
        latest[1](*latest[2])
        self.assertEqual(nvda["ui"].messages, ["Group Kitchen"])
        nvda["ui"].messages.clear()
        app.script_nextGroup(None)
        while nvda["core"].calls:
            call = nvda["core"].calls.pop()
            call[1](*call[2])
        # Older callbacks were already exercised; only the newest sequence can speak.
        self.assertEqual(nvda["ui"].messages, [])
        def unavailable():
            raise sonos.ControlUnavailable()
        app._groupInfo = unavailable
        app.script_nextGroup(None)
        self.assertTrue(keyboard.created[-1].sent)

    def test_artwork_uses_visible_image_bounds_and_closes_clipboard(self):
        from collections import namedtuple
        Rect = namedtuple("Rect", "left top width height")
        image = sonos.UIA(role="graphic")
        image.location, image.next = Rect(20, 30, 225, 225), None
        button = sonos.UIA(role="button", UIAAutomationId="albumArtButton_1")
        button.next = image
        panel = types.SimpleNamespace(firstChild=button)
        app = sonos.AppModule()
        app._root = lambda: object()
        calls = []
        wx = types.SimpleNamespace(
            Bitmap=lambda w, h: (w, h), ScreenDC=lambda: object(), NullBitmap=None,
            BitmapDataObject=lambda bitmap: bitmap, Point=lambda x, y: (x, y), NOT_FOUND=-1,
            Display=types.SimpleNamespace(GetFromPoint=lambda point: 0),
        )
        class Memory:
            def __init__(self, bitmap):
                pass
            def Blit(self, dx, dy, w, h, screen, x, y):
                calls.append((x, y, w, h))
                return True
            def SelectObject(self, bitmap):
                calls.append("released")
        wx.MemoryDC = Memory
        wx.TheClipboard = types.SimpleNamespace(
            Open=lambda: True, SetData=lambda data: True, Flush=lambda: True,
            Close=lambda: calls.append("closed"),
        )
        original_find = sonos._find
        sonos._find = lambda *args, **kwargs: panel
        sys.modules["wx"] = wx
        nvda["ui"].messages.clear()
        try:
            app._copyArtwork()
            self.assertEqual(calls, [(20, 30, 225, 225), "released", "closed"])
            self.assertEqual(nvda["ui"].messages, ["Album artwork copied."])
            calls.clear()
            image.states = {"offscreen"}
            with self.assertRaises(sonos.ControlUnavailable):
                app._copyArtwork()
            self.assertEqual(calls, [])
            image.states = set()
            wx.TheClipboard.SetData = lambda data: False
            app._copyArtwork()
            self.assertEqual(calls[-1], "closed")
            self.assertEqual(nvda["ui"].messages[-1], "Could not copy album artwork.")
        finally:
            sonos._find = original_find
            sys.modules.pop("wx", None)

    def test_playback_toggles_remove_only_redundant_description_and_shortcut(self):
        app = sonos.AppModule()
        toggle = sonos.ButtonLabels(name="Crossfade", role="toggle", states={"pressed"},
                                      UIAAutomationId="crossfadeToggleButton")
        classes = []
        app.chooseNVDAObjectOverlayClasses(toggle, classes)
        self.assertEqual(classes, [sonos.ButtonLabels])
        self.assertEqual((toggle.name, toggle.role, toggle.states), ("Crossfade", "toggle", {"pressed"}))
        self.assertEqual(toggle.description, "")
        self.assertEqual(toggle.keyboardShortcut, "")
        toggle.UIAFullDescription = "Crossfade is on"
        toggle.UIAHelpText = "fallback"
        app._transport = lambda identifier: toggle
        nvda["ui"].messages.clear()
        app.script_reportCrossfade(None)
        self.assertEqual(nvda["ui"].messages, ["Crossfade is on"])
        toggle.UIAFullDescription = ""
        toggle.UIAHelpText = "Crossfade is off"
        app._reportState("crossfadeToggleButton")
        self.assertEqual(nvda["ui"].messages[-1], "Crossfade is off")
        for identifier in ("muteButton", "repeatToggleButton", "shuffleToggleButton"):
            toggle.UIAAutomationId = identifier
            classes = []
            app.chooseNVDAObjectOverlayClasses(toggle, classes)
            self.assertEqual(classes, [sonos.ButtonLabels])
        for identifier in ("otherToggle", "zoneGroupScrollViewer"):
            toggle.UIAAutomationId = identifier
            classes = []
            app.chooseNVDAObjectOverlayClasses(toggle, classes)
            self.assertEqual(classes, [])

    def test_missing_slider_has_concise_message_for_all_time_commands(self):
        app = sonos.AppModule()
        def missing(identifier, root=None, **kwargs):
            raise sonos.ControlUnavailable(identifier)
        app._transport = missing
        nvda["ui"].messages.clear()
        for command in (app.script_reportCurrent, app.script_reportRemaining, app.script_reportScrub):
            command(None)
        app._run(lambda: app._seek(5))
        self.assertEqual(nvda["ui"].messages, ["No track slider"] * 4)
        app._transport = lambda identifier, root=None, **kwargs: types.SimpleNamespace(UIARangeValuePattern=None)
        app.script_reportScrub(None)
        self.assertEqual(nvda["ui"].messages[-1], "No track slider")
        app._run(lambda: missing("volume"))
        self.assertEqual(nvda["ui"].messages[-1], "This control is unavailable in the current Sonos view.")

    def test_button_cleanup_is_limited_to_confirmed_controls(self):
        app = sonos.AppModule()
        button = sonos.ButtonLabels(name="Back", role="button", UIAAutomationId="Button_1")
        button.rawShortcut = "Back"
        classes = []
        app.chooseNVDAObjectOverlayClasses(button, classes)
        self.assertEqual(classes, [sonos.ButtonLabels])
        self.assertEqual((button.description, button.keyboardShortcut), ("", ""))
        self.assertEqual((button.name, button.role), ("Back", "button"))
        for identifier, shortcut in (("otherButton", "Back"), ("Button_1", "Alt+LeftArrow")):
            other = sonos.UIA(name="Other", role="button", UIAAutomationId=identifier)
            other.rawDescription, other.rawShortcut = "Useful help", shortcut
            classes = []
            app.chooseNVDAObjectOverlayClasses(other, classes)
            self.assertEqual(classes, [])
            self.assertEqual(other._get_description(), "Useful help")
            self.assertEqual(other._get_keyboardShortcut(), shortcut)

    def test_sonos_action_labels_and_eq_name(self):
        for identifier, name, description, shortcut in (
            ("playButton", "Play/Pause", "", "Toggle Play"),
            ("PART_OKButton", "OK", "", "\r"),
            ("PART_CancelButton", "Cancel", "", "\x1b"),
            ("pauseAllButton_1", "Pause All", "Pause All", "Pause All"),
            ("alarmsButton_1", "Alarms", "Alarms", "Alarms"),
            ("Button_1", "Save to Your Music", "", "Now Playing Button"),
            ("Button_1", "Remove from Your Music", "", "Now Playing Button"),
            ("Button_1", "Info and Options", "Info & Options", "Info"),
        ):
            button = sonos.ButtonLabels(name=name, role="button", UIAAutomationId=identifier)
            button.rawDescription, button.rawShortcut = description, shortcut
            classes = []
            sonos.AppModule().chooseNVDAObjectOverlayClasses(button, classes)
            self.assertEqual(classes, [sonos.ButtonLabels])
            self.assertEqual(button._get_name(), name)
            self.assertEqual(button.description, "")
            self.assertEqual(button.keyboardShortcut, "")
        eq = sonos.ButtonLabels(role="button", UIAAutomationId="equalizerMenuButton")
        eq.rawDescription = "Music EQ"
        self.assertEqual(eq._get_name(), "Music EQ")
        eq.name = eq._get_name()  # Simulate NVDA's automatic name property.
        self.assertEqual(eq.description, "")

    def test_eq_speaker_menu_uses_child_room_names(self):
        app = sonos.AppModule()
        for room in ("Office", "Bedroom"):
            item = sonos.ShortcutItem(role="menuitem", name="Sonos.Controller.Desktop.SCLib.ViewModel.ZonePlayerViewModel")
            item.firstChild = types.SimpleNamespace(name="", next=types.SimpleNamespace(name=room))
            classes = []
            app.chooseNVDAObjectOverlayClasses(item, classes)
            self.assertEqual(classes, [sonos.ShortcutItem])
            self.assertEqual(item._get_name(), room)
            self.assertEqual(item.role, "menuitem")
        item.name = "Ordinary menu item"
        classes = []
        app.chooseNVDAObjectOverlayClasses(item, classes)
        self.assertEqual(classes, [])


    def test_alarm_enabled_label_is_scoped_and_preserves_checkbox_state(self):
        app = sonos.AppModule()
        checkbox = sonos.AlarmEnabledCheckbox(UIAElement=object(), role="checkbox", states={"checked"})
        client = Mock()
        walker = client.CreateTreeWalker.return_value
        walker.GetParentElement.return_value = object()
        with patch.object(sonos.UIAHandler.handler, "clientObject", client):
            for title in ("Alarms", "Wecker", "Alarmes", ""):
                checkbox.windowText = title
                classes = []
                app.chooseNVDAObjectOverlayClasses(checkbox, classes)
                self.assertEqual(classes, [sonos.AlarmEnabledCheckbox])
            client.CreatePropertyCondition.assert_called_with(30011, "AlarmList")
            walker.GetParentElement.assert_called_with(checkbox.UIAElement)
            self.assertEqual(checkbox._get_name(), "Enabled")
            self.assertEqual((checkbox.role, checkbox.states), ("checkbox", {"checked"}))
            for name, identifier in (("Repeat", ""), ("", "otherCheckbox")):
                checkbox.name, checkbox.UIAAutomationId = name, identifier
                classes = []
                app.chooseNVDAObjectOverlayClasses(checkbox, classes)
                self.assertEqual(classes, [])
            checkbox.name = checkbox.UIAAutomationId = ""
            walker.GetParentElement.return_value = None
            classes = []
            app.chooseNVDAObjectOverlayClasses(checkbox, classes)
            self.assertEqual(classes, [])
            walker.GetParentElement.side_effect = sonos.COMError()
            app.chooseNVDAObjectOverlayClasses(checkbox, classes)
            self.assertEqual(classes, [])
        self.assertFalse(hasattr(app, "script_saveMusic"))

    def test_alarm_labels_use_ids_and_only_adjacent_cached_elements(self):
        app = sonos.AppModule()
        client = Mock()
        walker = client.RawViewWalker
        with patch.object(sonos.UIAHandler.handler, "clientObject", client):
            for identifier, name in (("PART_Hours", "Hour"), ("PART_Minutes", "Minute")):
                obj = sonos.UIA(role="edit", UIAAutomationId=identifier)
                obj.value, obj.states = "07", {"editable"}
                app.event_NVDAObject_init(obj)
                self.assertEqual((obj.name, obj.value, obj.states), (name, "07", {"editable"}))
            self.assertEqual(client.mock_calls, [])  # Time fields must never walk the UIA tree.
            for identifier in ("PART_AMPM", "PART_EditableTextBox"):
                obj = sonos.UIA(role="combobox", UIAAutomationId=identifier)
                app.event_NVDAObject_init(obj)
                self.assertEqual(obj.name, "")
            self.assertEqual(client.mock_calls, [])
            parent = types.SimpleNamespace(CachedAutomationId="CommonDialogWindow_1")
            walker.GetParentElementBuildCache.return_value = parent
            for role, identifier, labelId, names in (
                ("combobox", "", "Label_3", ("Room", "Raum")),
                ("edit", "TextBox_1", "Label_4", ("Music", "Musik")),
                ("slider", "", "Label_6", ("Volume", "Lautstärke")),
                ("edit", "firstResultTextBox_1", "firstLabelTextBlock_1", ("Streaming URL", "Streaming-URL")),
                ("edit", "secondResultTextBox_1", "secondLabelTextBlock_1", ("Station Name", "Sendername")),
            ):
                for name in names:
                    label = types.SimpleNamespace(CachedAutomationId=labelId, CachedName=name)
                    walker.GetPreviousSiblingElementBuildCache.return_value = label
                    obj = sonos.UIA(UIAElement=object(), role=role, UIAAutomationId=identifier)
                    client.reset_mock()
                    app.event_NVDAObject_init(obj)
                    self.assertEqual(obj.name, name)
                    self.assertEqual(len(client.mock_calls), 2)  # Parent and adjacent label, never a search.
            obj.name = "Native label"
            client.reset_mock()
            app.event_NVDAObject_init(obj)
            self.assertEqual(obj.name, "Native label")
            self.assertEqual(client.mock_calls, [])
            obj.name = ""
            parent.CachedAutomationId = "OtherDialog"
            app.event_NVDAObject_init(obj)
            self.assertEqual(obj.name, "")
            parent.CachedAutomationId = "CommonDialogWindow_1"
            label.CachedAutomationId = "Label_1"
            app.event_NVDAObject_init(obj)
            self.assertEqual(obj.name, "")
            walker.GetPreviousSiblingElementBuildCache.return_value = None
            app.event_NVDAObject_init(obj)
            self.assertEqual(obj.name, "")
            walker.GetParentElementBuildCache.side_effect = sonos.COMError()
            app.event_NVDAObject_init(obj)
            self.assertEqual(obj.name, "")

    def test_raw_enter_and_escape_shortcuts_are_suppressed_for_any_button(self):
        for identifier, name, shortcut in (("cancelButton_1", "Cancel", "\x1b"),
                                            ("nextButton_1", "Next", "\r"),
                                            ("otherButton", "Abbrechen", "\x1b")):
            button = sonos.UIA(role="button", name=name, UIAAutomationId=identifier)
            button.rawShortcut, button.rawDescription = shortcut, "Useful description"
            sonos.AppModule().chooseNVDAObjectOverlayClasses(button, [])
            self.assertEqual(button.keyboardShortcut, "")
            self.assertEqual((button.name, button._get_description()), (name, "Useful description"))
        button.rawShortcut = "Alt+C"
        del button.keyboardShortcut
        sonos.AppModule().chooseNVDAObjectOverlayClasses(button, [])
        self.assertFalse(hasattr(button, "keyboardShortcut"))

    def test_diagnostics_button_drops_trailing_ellipsis_only(self):
        for name, expected in (("Submit Diagnostics…", "Submit Diagnostics"),
                               ("Submit Diagnostics...", "Submit Diagnostics"),
                               ("Diagnose senden…", "Diagnose senden")):
            button = sonos.ButtonLabels(role="button", name=name, UIAAutomationId="submitDiagnosticsButton_1")
            classes = []
            sonos.AppModule().chooseNVDAObjectOverlayClasses(button, classes)
            self.assertEqual(classes, [sonos.ButtonLabels])
            self.assertEqual(button._get_name(), expected)
            button.UIAAutomationId = "otherButton"
            self.assertEqual(button._get_name(), name)

    def test_about_fields_use_adjacent_labels_without_changing_values(self):
        app = sonos.AppModule()
        client = Mock()
        walker = client.RawViewWalker
        parent = types.SimpleNamespace(CachedAutomationId="Window_1")
        walker.GetParentElementBuildCache.return_value = parent
        with patch.object(sonos.UIAHandler.handler, "clientObject", client):
            for identifier, labelId, heading, expected in (
                ("TextBlock_3", "TextBlock_2", "Version:", "Version"),
                ("TextBox_2", "TextBlock_10", "Sonos OS:", "Sonos OS"),
                ("TextBlock_5", "TextBlock_4", "Build:", "Build"),
                ("TextBlock_7", "TextBlock_6", "Sonos ID:", "Sonos ID"),
                ("TextBlock_3", "TextBlock_2", "Versión:", "Versión"),
                ("TextBox_1", "TextBlock_7", "", "System information"),
            ):
                label = types.SimpleNamespace(CachedAutomationId=labelId, CachedName=heading)
                walker.GetPreviousSiblingElementBuildCache.return_value = label
                obj = sonos.UIA(role="edit", UIAAutomationId=identifier)
                obj.value = "Original value"
                client.reset_mock()
                app.event_NVDAObject_init(obj)
                self.assertEqual((obj.name, obj.value), (expected, "Original value"))
                self.assertEqual(len(client.mock_calls), 2)
                label.CachedAutomationId = "OtherLabel"
                obj.name = ""
                app.event_NVDAObject_init(obj)
                self.assertEqual(obj.name, "")
            parent.CachedAutomationId = "CommonDialogWindow_1"
            label.CachedAutomationId = "TextBlock_7"
            app.event_NVDAObject_init(obj)
            self.assertEqual(obj.name, "")

    def test_music_select_name_reads_current_music_without_searching(self):
        app = sonos.AppModule()
        client = Mock()
        walker = client.RawViewWalker
        walker.GetParentElementBuildCache.return_value = types.SimpleNamespace(CachedAutomationId="CommonDialogWindow_1")
        music = Mock(CachedAutomationId="TextBox_1")
        label = types.SimpleNamespace(CachedAutomationId="Label_4", CachedName="Music")
        button = sonos.AlarmMusicButton(UIAElement=object(), role="button", name="Select…", UIAAutomationId="Button_1")
        with patch.object(sonos.UIAHandler.handler, "clientObject", client):
            walker.GetPreviousSiblingElementBuildCache.side_effect = [music, label]
            classes = []
            app.chooseNVDAObjectOverlayClasses(button, classes)
            self.assertEqual(classes, [sonos.AlarmMusicButton])
            self.assertEqual(len(client.mock_calls), 3)
            client.reset_mock()
            for value in ("Sonos Chime", "Different station"):
                music.GetCurrentPropertyValue.return_value = value
                self.assertEqual(button._get_name(), "Music " + value + " Select…")
            self.assertEqual(client.mock_calls, [])  # Re-reading the name never walks the tree.
            music.GetCurrentPropertyValue.assert_called_with(30045)
            button._sonosMusicLabel, button.name = "Musik", "Auswählen…"
            self.assertEqual(button._get_name(), "Musik Different station Auswählen…")
            music.GetCurrentPropertyValue.side_effect = sonos.COMError()
            self.assertEqual(button._get_name(), "Auswählen…")
            label.CachedAutomationId = "OtherLabel"
            walker.GetPreviousSiblingElementBuildCache.side_effect = [music, label]
            classes = []
            app.chooseNVDAObjectOverlayClasses(button, classes)
            self.assertEqual(classes, [])

    def test_alarm_section_labels_preserve_checkbox_names_and_states(self):
        app = sonos.AppModule()
        client = Mock()
        walker = client.RawViewWalker
        walker.GetParentElementBuildCache.return_value = types.SimpleNamespace(CachedAutomationId="CommonDialogWindow_1")
        with patch.object(sonos.UIAHandler.handler, "clientObject", client):
            for identifier, labelId, heading, name in (
                ("CheckBox_1", "Label_5", "Schedule", "Once Only"),
                ("CheckBox_11", "Label_7", "Duration", "No Limit"),
                ("CheckBox_1", "Label_5", "Zeitplan", "Nur einmal"),
                ("CheckBox_11", "Label_7", "Dauer", "Unbegrenzt"),
            ):
                label = types.SimpleNamespace(CachedAutomationId=labelId, CachedName=heading)
                walker.GetPreviousSiblingElementBuildCache.return_value = label
                obj = sonos.UIA(role="checkbox", name=name, UIAAutomationId=identifier, states={"checked"})
                client.reset_mock()
                app.event_NVDAObject_init(obj)
                self.assertEqual(obj.name, heading + " " + name)
                self.assertEqual(obj.states, {"checked"})
                self.assertEqual(len(client.mock_calls), 2)
                label.CachedAutomationId = "OtherLabel"
                obj.name = name
                app.event_NVDAObject_init(obj)
                self.assertEqual(obj.name, name)
            day = sonos.UIA(role="checkbox", name="Monday", UIAAutomationId="CheckBox_2")
            client.reset_mock()
            app.event_NVDAObject_init(day)
            self.assertEqual(day.name, "Monday")
            self.assertEqual(client.mock_calls, [])

    def test_sleep_timer_keeps_countdown_without_repeating_base_label(self):
        for label in ("Sleep Timer", "Schlummermodus"):
            button = sonos.ButtonLabels(name=label + " (0:30)", role="button", UIAAutomationId="sleepTimerButton_1")
            button.rawDescription = button.rawShortcut = label
            self.assertEqual(button._get_name(), label + " (0:30)")
            self.assertEqual(button.description, "")
            self.assertEqual(button.keyboardShortcut, "")
            classes = []
            sonos.AppModule().chooseNVDAObjectOverlayClasses(button, classes)
            self.assertEqual(classes, [sonos.ButtonLabels])


    def test_group_members_use_selected_raw_group_and_cached_names(self):
        from unittest.mock import Mock, patch
        app = sonos.AppModule()
        root = object()
        app._root = lambda: root
        groups = object()
        names = ["Office", "Bedroom", "Lounge", "Office", "Bedroom", "Lounge", ""]
        cacheProperties = []
        cache = types.SimpleNamespace(AddProperty=cacheProperties.append)
        rooms = types.SimpleNamespace(Length=len(names), GetElement=lambda i: types.SimpleNamespace(CachedName=names[i]))
        def findRooms(scope, condition, request):
            self.assertEqual(scope, nvda["UIAHandler"].TreeScope_Descendants)
            self.assertEqual(condition, (nvda["UIAHandler"].UIA_AutomationIdPropertyId, "name_1"))
            self.assertIs(request, cache)
            return rooms
        selected = types.SimpleNamespace(FindAllBuildCache=findRooms)
        def makeWalker(condition):
            self.assertEqual(condition, (
                (nvda["UIAHandler"].UIA_AutomationIdPropertyId, "RadioButton_1"),
                (nvda["UIAHandler"].UIA_SelectionItemIsSelectedPropertyId, True)))
            return types.SimpleNamespace(GetFirstChildElementBuildCache=lambda element, request: selected)
        client = types.SimpleNamespace(
            CreatePropertyCondition=lambda prop, value: (prop, value),
            CreateAndCondition=lambda first, second: (first, second),
            CreateTreeWalker=makeWalker,
            CreateCacheRequest=lambda: cache,
        )
        zone_panel = types.SimpleNamespace(UIAElement=groups)
        def find(parent, identifier):
            if identifier == "zonesPanel":
                self.assertIs(parent, root)
                return zone_panel
            self.assertEqual(identifier, "zoneGroupScrollViewer")
            self.assertIs(parent, zone_panel)
            return types.SimpleNamespace(UIAElement=groups)
        with patch.object(sonos, "_find", side_effect=find), \
             patch.object(nvda["UIAHandler"].handler, "clientObject", client), \
             patch.object(sonos, "UIA", side_effect=AssertionError("Do not wrap room elements")):
            self.assertEqual(app._groupMembers(), "Office, Bedroom, Lounge")
            self.assertEqual(cacheProperties, [nvda["UIAHandler"].UIA_NamePropertyId])
            selected = None
            with self.assertRaises(sonos.ControlUnavailable):
                app._groupMembers()
        app._groupInfo = lambda: "Office + 2"
        with patch.object(app, "_groupMembers", side_effect=sonos.ControlUnavailable):
            app.script_reportGroup(None)
            self.assertEqual(nvda["ui"].messages[-1], "Group Office + 2")

    def test_queue_count_reports_singular_plural_and_rejects_missing_counts(self):
        from unittest.mock import Mock, patch
        app = sonos.AppModule()
        root, queue = object(), object()
        app._root = lambda: root
        label = ["0 songs"]
        def find(parent, identifier, **kwargs):
            if identifier == "queuePanel":
                self.assertIs(parent, root)
                return queue
            self.assertIs(parent, queue)
            self.assertEqual(identifier, "trackCount_1")
            return types.SimpleNamespace(name=label[0])
        with patch.object(sonos, "_find", side_effect=find):
            for text, expected in (("0 songs", "0 tracks in queue"), ("1 song", "1 track in queue"),
                                   ("50 songs", "50 tracks in queue"), ("1,000 songs", "1000 tracks in queue"),
                                   ("1.000 Titel", "1000 tracks in queue"), ("1\u202f000 titres", "1000 tracks in queue")):
                label[0] = text
                app.script_reportQueue(None)
                self.assertEqual(nvda["ui"].messages[-1], expected)
            for text in ("", "No queue", "-1 songs", "1.5 songs", "Song [30/50]"):
                label[0] = text
                app.script_reportQueue(None)
                self.assertEqual(nvda["ui"].messages[-1], "This control is unavailable in the current Sonos view.")
        with patch.object(sonos, "_find", side_effect=sonos.ControlUnavailable):
            app.script_reportQueue(None)
            self.assertEqual(nvda["ui"].messages[-1], "This control is unavailable in the current Sonos view.")
        self.assertEqual(app.script_reportQueue.scriptMetadata["gesture"], "kb:alt+shift+q")

if __name__ == "__main__":
    unittest.main()
