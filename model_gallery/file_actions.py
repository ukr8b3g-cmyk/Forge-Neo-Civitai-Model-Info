"""Filesystem operations for the model selected in Forge's registered card list."""
import errno
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .storage import (ASSET_KEY, cover_path, examples_path, identity, is_examples_folder, legacy_examples_path,
                      linked, read_examples, read_state, signature, write_state)


class FileActionError(Exception):
    def __init__(self, en, ja, status=409):
        super().__init__(en)
        self.detail = {'en': en, 'ja': ja}
        self.status = status


def version(path):
    info = path.stat()
    return [identity(path), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def digest(values):
    return hashlib.sha256(json.dumps(values).encode('utf-8')).hexdigest()


def valid_directory(path, roots):
    if not path.is_absolute() or '..' in path.parts:
        return False
    return any(path.is_relative_to(root) and path.is_dir() and path.resolve() == root.resolve() / path.relative_to(root)
               for root in roots)


def destinations(roots, current):
    found = {}
    current = current.resolve()
    for root in dict.fromkeys(roots):
        for base, children, _ in os.walk(root):
            folder = Path(base)
            children[:] = sorted(name for name in children if not is_examples_folder(folder / name) and not linked(folder / name))
            physical = folder.resolve()
            if physical != current:
                found.setdefault(physical, str(folder))
    return sorted(found.values(), key=str.casefold)


def related_names(model, preview_extensions):
    suffixes = {'.json', '.civitai.info', '.metadata.json', '.txt', '.description.txt', '.yaml', '.yml'}
    for ext in preview_extensions:
        suffixes.update(('.' + ext, '.preview.' + ext))
    return {model.stem + suffix for suffix in suffixes} | {model.name + '.json'}


def sidecars(model, preview_extensions):
    paths = [model.with_name(name) for name in sorted(related_names(model, preview_extensions))]
    index = examples_path(model)
    paths.append(index)
    existing = [p for p in paths if os.path.lexists(p)]
    if any(linked(p) or not p.is_file() for p in existing):
        raise FileActionError('A related file is a link or directory.', '関連ファイルにリンクまたはフォルダが含まれています。')
    if index in existing and model.is_file():
        state = read_examples(model, signature(model))
        if not state:
            raise FileActionError('The examples index is invalid.', '作例の索引を確認してください。')
        examples = [model.with_name(f'{model.stem}_{state["files"][row["key"]]}.webp') for row in state['images']]
        existing.extend(dict.fromkeys(examples))
    folder = legacy_examples_path(model)
    if not os.path.lexists(folder):
        return existing
    if linked(folder) or not folder.is_dir():
        raise FileActionError('The examples folder is invalid.', '作例フォルダーを確認してください。')
    examples = sorted(folder.iterdir())
    if any(linked(p) or not p.is_file() or
           (p.name != 'gallery.json' and not (p.suffix == '.webp' and ASSET_KEY.fullmatch(p.stem))) for p in examples):
        raise FileActionError('The examples folder contains unrelated files.', '作例フォルダーに関連外のファイルがあります。')
    return existing + examples


def shared_sidecars(model, companions, preview_extensions):
    if not companions:
        return False
    weights = {'.ckpt', '.safetensors', '.gguf', '.pt', '.pth', '.bin', '.sft'}
    names = {p.name.casefold() for p in companions if p.parent.name != legacy_examples_path(model).name}
    for sibling in model.parent.iterdir():
        if sibling != model and sibling.suffix.lower() in weights:
            if names.intersection(n.casefold() for n in related_names(sibling, preview_extensions)):
                return True
    return False


def inspect_files(model, roots, preview_extensions):
    if not valid_directory(model.parent, roots) or linked(model) or not model.is_file():
        raise FileActionError('Choose a regular model file inside a registered folder.', '登録フォルダ内のモデルファイルを選んでください。', 400)
    companions = sidecars(model, preview_extensions)
    if shared_sidecars(model, companions, preview_extensions):
        raise FileActionError('Another model shares related files in this folder.', '同じフォルダの別モデルと関連ファイルを共有しています。')
    files = [model, *companions]
    return files, digest([version(p) for p in files])


def rename_file(source, target):
    if os.name == 'nt':
        source.rename(target)  # Windows fails if the destination exists.
    else:
        os.link(source, target)
        try:
            source.unlink()
        except OSError:
            target.unlink()
            raise


def move_file(source, target):
    try:
        rename_file(source, target)
        return
    except OSError as exc:
        if exc.errno != errno.EXDEV and getattr(exc, 'winerror', None) != 17:
            raise
    before = version(source)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
        stage = Path(tmp.name)
    try:
        shutil.copy2(source, stage)
        if version(source) != before or stage.stat().st_size != before[3]:
            raise OSError('Source changed during copy')
        rename_file(stage, target)
        try:
            source.unlink()
        except OSError:
            target.unlink()
            raise
    finally:
        stage.unlink(missing_ok=True)


def move(files, destination, roots, preview_extensions, gallery):
    model = files[0]
    if not valid_directory(destination, roots) or destination.samefile(model.parent):
        raise FileActionError('Choose another folder of the same model type.', '同じモデル種別の別フォルダを選んでください。', 400)
    target = destination / model.name
    source_examples, target_examples = legacy_examples_path(model), legacy_examples_path(target)
    next_gallery = gallery.parent / identity(target)
    if (os.path.lexists(target) or os.path.lexists(target_examples) or sidecars(target, preview_extensions)
            or shared_sidecars(target, files[1:], preview_extensions) or os.path.lexists(next_gallery)):
        raise FileActionError('The destination already has this model or related files.', '移動先に同名のモデルまたは関連ファイルがあります。')
    if os.path.lexists(gallery) and (linked(gallery) or not gallery.is_dir()):
        raise FileActionError('The gallery folder is invalid.', '作例フォルダを確認してください。')
    state = read_state(gallery, signature(model))
    cover = cover_path(model)
    owns_cover = bool(state.get('cover_stamp') and cover.is_file() and signature(cover) == state['cover_stamp'])
    moved = []
    created_examples = False
    try:
        if any(path.parent == source_examples for path in files[1:]):
            target_examples.mkdir()
            created_examples = True
        # Publish the model last. A rescan cannot find a half-copied model.
        for src in [*files[1:], model]:
            dst = destination / src.relative_to(model.parent)
            move_file(src, dst)
            moved.append((src, dst))
        if gallery.is_dir():
            gallery.rename(next_gallery)
            try:
                if state:
                    updated = dict(state, signature=signature(target))
                    if owns_cover:
                        updated['cover_stamp'] = signature(cover_path(target))
                    if updated != state:
                        write_state(next_gallery, updated)
            except OSError:
                next_gallery.rename(gallery)
                raise
    except OSError:
        failed = []
        for src, dst in reversed(moved):
            try:
                move_file(dst, src)
            except OSError:
                failed.append(src.name)
        if failed:
            names = ', '.join(failed)
            raise FileActionError('Move interrupted. Check both folders for ' + names,
                                  '移動が中断しました。両方のフォルダを確認してください。 ' + names)
        if created_examples:
            remove_empty_folder(target_examples)
        raise
    if created_examples:
        remove_empty_folder(source_examples)


def remove_empty_folder(folder):
    try:
        folder.rmdir()
    except OSError:
        pass


def recycle(files):
    paths = [str(p) for p in files]
    try:
        if os.name == 'nt':
            # Only constant code is passed to PowerShell. Unicode filenames travel via stdin.
            shell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
            command = ("$ErrorActionPreference='Stop'; Add-Type -LiteralPath './Recycle.cs'; "
                       "[ModelInfoRecycle]::Send([string[]](ConvertFrom-Json -InputObject ([Console]::In.ReadToEnd())))")
            # Forge launchers may set LIB to unrelated or obsolete Python build paths.
            environment = os.environ.copy()
            environment.pop('LIB', None)
            subprocess.run([str(shell), '-NoProfile', '-NonInteractive', '-Sta', '-Command', command],
                           input=json.dumps(paths).encode('ascii'), cwd=Path(__file__).parent,
                           env=environment, capture_output=True, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            from send2trash import send2trash
            send2trash(paths)
        if any(os.path.lexists(path) for path in paths):
            raise OSError('Recycle operation incomplete')
        folder = legacy_examples_path(files[0])
        if any(path.parent == folder for path in files[1:]):
            remove_empty_folder(folder)
    except (OSError, ImportError, subprocess.SubprocessError) as exc:
        gone = ', '.join(p.name for p in files if not os.path.lexists(p))
        en = 'Could not move the files to the Recycle Bin.'
        ja = 'ごみ箱に移せませんでした。'
        if gone:
            en += ' Check the Recycle Bin for ' + gone
            ja += 'ごみ箱を確認してください。 ' + gone
        raise FileActionError(en, ja) from exc
