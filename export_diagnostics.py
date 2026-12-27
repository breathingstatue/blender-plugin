"""Bounded texture diagnostics: up to three warnings per mesh."""
from collections import Counter


class TextureDiagnostics:
    def __init__(self, obj, mesh, prefix, uv_layer):
        self.obj = obj
        self.mesh_name = mesh.name
        self.prefix = prefix
        self.has_uv = uv_layer is not None
        self.sources = Counter()
        self.results = Counter()
        self.issues = Counter()
        self.examples = {}

    def warn(self, reason, example=''):
        self.issues[reason] += 1
        self.examples.setdefault(reason, example)

    def record(self, face, texture, source, image=None):
        self.sources[source] += 1
        result = 'animated' if source == 'animation' and texture >= 0 else (
            'textured' if texture >= 0 else 'untextured')
        self.results[result] += 1
        if texture >= 0 or source == 'vertex colours':
            return
        if source.startswith('texture numbers'):
            reason = 'Texture Number layer contains negative pages (-1 means untextured)'
        elif source == 'animation':
            reason = 'Anim Slot layer contains negative indices'
        elif image is not None:
            reason = 'Image name does not map to a texture page; check Texture Base and image name'
        else:
            reason = 'No usable texture resolved from material; check image nodes and texture names'
        example = ''
        if reason not in self.examples:
            slot = face.material_index
            mat = self.obj.material_slots[slot].material if slot < len(self.obj.material_slots) else None
            images = [node.image for node in mat.node_tree.nodes
                      if node.type == 'TEX_IMAGE' and node.image] if mat and mat.node_tree else []
            example = (f'face={face.index}, slot={slot}, material={mat.name if mat else None!r}, '
                       f'images={[(im.name, im.filepath) for im in images[:3]]!r}')
            if image is not None:
                example += f', resolved image={image.name!r}, path={image.filepath!r}'
        self.warn(reason, example)

    def report(self):
        if not self.sources:
            return
        prefix = f'[Re-Volt Export] {self.obj.name!r} / {self.mesh_name!r}'
        if not self.has_uv and (self.results['textured'] or self.results['animated']):
            self.warn('UVMap is missing; exported texture coordinates use defaults')
        for reason, count in list(self.issues.items())[:3]:
            example = self.examples[reason]
            print(f'{prefix} WARNING: {reason} (count={count})'
                  + (f'; example: {example}' if example else ''))
        if len(self.issues) > 3:
            print(f'{prefix}: {len(self.issues) - 3} additional warning categories omitted.')
