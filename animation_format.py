"""RVGL object animation definitions, retaining source spans for lossless edits."""
from dataclasses import dataclass, field
from functools import lru_cache
import math
import re


TOKEN = re.compile(r';[^\n]*|"[^"\r\n]*"|[{}]|[^\s{};"]+|[^\s]')
VECTORS = {'translation', 'rotationaxis', 'offsettranslation', 'offsetrotationaxis'}
NUMBERS = {'time', 'rotationamount', 'offsetrotationamount'}
LIMITS = {'slot': (0, 255), 'mode': (0, 2), 'boneid': (0, 15), 'parent': (0, 15),
          'modelid': (-1, 63), 'framenr': (0, 255), 'type': (0, 4)}
BOOLS = {'visible', 'needstrigger', 'triggeronce', 'precountdown'}


@dataclass
class Block:
    kind: str
    fields: dict = field(default_factory=dict)
    spans: dict = field(default_factory=dict)
    children: list = field(default_factory=list)
    close: int = 0

    def indexed(self, kind, key):
        result = {}
        for child in self.children:
            if child.kind == kind:
                number = child.fields.get(key, 0)
                if number in result:
                    raise ValueError(f'Duplicate {key} {number} in {self.kind}.')
                result[number] = child
        return dict(sorted(result.items()))


def value_for(key, values):
    if key in VECTORS or key in NUMBERS:
        numbers = tuple(float(value) for value in values)
        if not all(map(math.isfinite, numbers)):
            raise ValueError(f'{key} requires finite numbers')
        if key.endswith('axis') and not any(numbers):
            raise ValueError(f'{key} needs a non-zero axis')
        if key == 'time' and numbers[0] < 0:
            raise ValueError('Time must be zero or positive')
        return numbers if key in VECTORS else numbers[0]
    if key in LIMITS:
        value = int(values[0])
        low, high = LIMITS[key]
        if not low <= value <= high:
            raise ValueError(f'{key} must be between {low} and {high}')
        return value
    if key in BOOLS:
        return {'true': True, 'false': False, '1': True, '0': False}[values[0].lower()]
    return values[0].strip('"')


@lru_cache(maxsize=4)
def parse(source):
    tokens = [m for m in TOKEN.finditer(source) if not m[0].startswith(';')]
    root = Block('file')
    stack = [root]
    models = {}
    i = 0
    if not tokens or tokens[0][0] != '{':
        raise ValueError('Expected an opening brace at the start of the animation file.')
    i += 1
    while i < len(tokens) and stack:
        token = tokens[i]
        key = token[0].lower()
        block = stack[-1]
        i += 1
        try:
            if key == '}':
                block.close = token.start()
                stack.pop()
                continue
            if not re.fullmatch(r'[a-z_]\w*', key):
                raise ValueError(f'Unexpected token {token[0]}')
            if i < len(tokens) and tokens[i][0] == '{':
                child = Block(key)
                block.children.append(child)
                stack.append(child)
                i += 1
                continue
            # Unknown directives (including attached light/sound/spark settings)
            # stay in the original text. Their field names can overlap motion fields.
            if block.kind == 'file' and key == 'model':
                count = 2
            elif block.kind in {'animation', 'bone', 'keyframe'} and key in VECTORS:
                count = 3
            elif block.kind in {'animation', 'bone', 'keyframe'} and key in (NUMBERS | LIMITS.keys() | BOOLS | {'name'}):
                count = 1
            else:
                while (i < len(tokens) and tokens[i][0] not in '{}'
                       and '\n' not in source[tokens[i-1].end():tokens[i].start()]):
                    i += 1
                continue
            args = tokens[i:i+count]
            if len(args) != count or any(m[0] in '{}' or m[0] == '"' for m in args):
                raise ValueError(f'Missing value for {key}')
            values = [m[0] for m in args]
            if key == 'model':
                number = int(values[0])
                if not 0 <= number < 64 or number in models:
                    raise ValueError(f'Invalid or duplicate model slot {number}')
                models[number] = values[1].strip('"')
            else:
                if key in block.fields:
                    raise ValueError(f'Duplicate {key}')
                block.fields[key] = value_for(key, values)
                block.spans[key] = (args[0].start(), args[-1].end())
            i += count
        except (ValueError, KeyError) as exc:
            line = source.count('\n', 0, token.start()) + 1
            raise ValueError(f'Line {line}: {exc}') from exc
    if stack or i != len(tokens):
        raise ValueError('Unbalanced braces in the animation file.')
    animations = root.indexed('animation', 'slot')
    if not animations:
        raise ValueError('The file contains no ANIMATION blocks.')
    for slot, anim in animations.items():
        bones = anim.indexed('bone', 'boneid')
        if 0 not in bones:
            raise ValueError(f'Slot {slot} needs a root bone (BoneID 0).')
        for number, bone in bones.items():
            parent = bone.fields.get('parent', 0)
            if number and (parent >= number or parent not in bones):
                raise ValueError(f'Slot {slot}, bone {number} has an invalid parent {parent}.')
            model = bone.fields.get('modelid', -1)
            if model != -1 and model not in models:
                raise ValueError(f'Slot {slot}, bone {number} references undefined model {model}.')
        frames = anim.indexed('keyframe', 'framenr')
        if not any(frame.fields.get('time', 1) > 0 for frame in frames.values()):
            raise ValueError(f'Slot {slot} needs a keyframe with positive duration.')
        for nr, frame in frames.items():
            unknown = frame.indexed('bone', 'boneid').keys() - bones.keys()
            if unknown:
                raise ValueError(f'Slot {slot}, frame {nr} references undefined bones {sorted(unknown)}.')
    return models, animations


def insert_fields(source, block, lines):
    pos = block.close
    start = source.rfind('\n', 0, pos) + 1
    indent = source[start:pos]
    if indent.strip():
        pos = block.close
        indent = ''
        prefix = '\n'
    else:
        pos = start
        prefix = ''
    return pos, pos, prefix + ''.join(indent + '  ' + line + '\n' for line in lines)


def field_edits(source, block, changes):
    edits, additions = [], []
    for name, value in changes.items():
        span = block.spans.get(name.lower())
        if span:
            edits.append((*span, value))
        else:
            additions.append(f'{name} {value}')
    if additions:
        edits.append(insert_fields(source, block, additions))
    return edits


def edited(source, edits):
    for start, end, value in sorted(edits, reverse=True):
        source = source[:start] + value + source[end:]
    parse(source)
    return source
