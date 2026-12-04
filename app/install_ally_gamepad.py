from pathlib import Path
import shutil
import datetime
import ast

root = Path(__file__).resolve().parent
target = root / 'modules' / 'gui' / 'emulator_screen.py'
module = root / 'modules' / 'gui' / 'ally_xinput.py'
source = root / 'ally_xinput.py'
if not target.is_file() or not source.is_file():
    raise SystemExit('Run from the main PokéBot folder, alongside pokebot.py and modules/')
original = target.read_text(encoding='utf-8')
imp = 'from modules.gui.ally_xinput import GamepadPoller\n'
init_line = '        self._ally_gamepad = GamepadPoller()\n'
update_line = '        self._ally_gamepad.update(context.emulator, context.bot_mode == "Manual")\n'
new = original
if imp not in new:
    new = imp + new
if init_line not in new:
    anchor = '        self._controls: EmulatorControls | None = None\n'
    if anchor not in new: raise SystemExit('Unknown emulator_screen.py layout: init anchor missing. No changes made.')
    new = new.replace(anchor, anchor + init_line, 1)
if update_line not in new:
    anchor = '    def update(self) -> None:\n'
    if anchor not in new: raise SystemExit('Unknown emulator_screen.py layout: update anchor missing. No changes made.')
    new = new.replace(anchor, anchor + update_line, 1)
ast.parse(new)
ast.parse(source.read_text(encoding='utf-8'))
if new != original:
    backup = target.with_name('emulator_screen.py.bak_gamepad_' + datetime.datetime.now().strftime('%Y%m%d_%H%M%S'))
    shutil.copy2(target, backup)
    target.write_text(new, encoding='utf-8')
    print('Backed up:', backup)
shutil.copy2(source, module)
print('Installed XInput controller support. Start PokéBot and select Manual mode.')
