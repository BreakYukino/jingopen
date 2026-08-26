const HEAD_RIGS = new Set([
  "hair_back", "hair_front", "ear_l", "ear_r", "face", "nose", "mouth",
  "brow_l", "brow_r", "eye_line_l", "eye_line_r", "eye_white_l", "eye_white_r",
  "iris_l", "iris_r",
]);

const BODY_INFLUENCE = {
  shoe_l: 0.08, shoe_r: 0.08, leg_l: 0.22, leg_r: 0.22, skirt: 1,
  body: 1, arm_l: 0.92, arm_r: 0.92, neck: 1, hair_back: 1,
};

function compile(gl, type, source) {
  const shader = gl.createShader(type);
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    throw new Error(gl.getShaderInfoLog(shader) || "Shader compilation failed");
  }
  return shader;
}

function createProgram(gl) {
  const vertex = compile(gl, gl.VERTEX_SHADER, `#version 300 es
    in vec2 a_position;
    in vec2 a_uv;
    uniform vec4 u_view;
    out vec2 v_uv;
    out vec2 v_position;
    void main() {
      vec2 normalized = (a_position - u_view.xy) / u_view.zw;
      gl_Position = vec4(normalized.x * 2.0 - 1.0, 1.0 - normalized.y * 2.0, 0.0, 1.0);
      v_uv = a_uv;
      v_position = a_position;
    }
  `);
  const fragment = compile(gl, gl.FRAGMENT_SHADER, `#version 300 es
    precision mediump float;
    uniform sampler2D u_texture;
    uniform float u_opacity;
    uniform bool u_debug;
    uniform bool u_clip;
    uniform vec2 u_clip_center;
    uniform vec2 u_clip_axis_x;
    uniform vec2 u_clip_axis_y;
    in vec2 v_uv;
    in vec2 v_position;
    out vec4 out_color;
    void main() {
      if (u_clip) {
        vec2 delta = v_position - u_clip_center;
        float determinant = u_clip_axis_x.x * u_clip_axis_y.y
          - u_clip_axis_x.y * u_clip_axis_y.x;
        if (abs(determinant) > 0.0001) {
          vec2 ellipse = vec2(
            (delta.x * u_clip_axis_y.y - delta.y * u_clip_axis_y.x) / determinant,
            (u_clip_axis_x.x * delta.y - u_clip_axis_x.y * delta.x) / determinant
          );
          if (dot(ellipse, ellipse) > 1.0) discard;
        }
      }
      out_color = u_debug
        ? vec4(0.96, 0.47, 0.40, 0.72)
        : texture(u_texture, v_uv) * u_opacity;
    }
  `);
  const program = gl.createProgram();
  gl.attachShader(program, vertex);
  gl.attachShader(program, fragment);
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    throw new Error(gl.getProgramInfoLog(program) || "Shader link failed");
  }
  return program;
}

function rotatePoint(x, y, pivot, radians, influence = 1) {
  const angle = radians * influence;
  const cosine = Math.cos(angle);
  const sine = Math.sin(angle);
  const dx = x - pivot[0];
  const dy = y - pivot[1];
  return [pivot[0] + dx * cosine - dy * sine, pivot[1] + dx * sine + dy * cosine];
}

function lineIndices(mesh) {
  const lines = [];
  const stride = mesh.columns + 1;
  for (let row = 0; row <= mesh.rows; row += 1) {
    for (let column = 0; column < mesh.columns; column += 1) {
      const at = row * stride + column;
      lines.push(at, at + 1);
    }
  }
  for (let column = 0; column <= mesh.columns; column += 1) {
    for (let row = 0; row < mesh.rows; row += 1) {
      const at = row * stride + column;
      lines.push(at, at + stride);
    }
  }
  return new Uint16Array(lines);
}

async function loadTexture(gl, url) {
  const image = new Image();
  image.decoding = "async";
  image.src = url;
  await image.decode();
  const texture = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, texture);
  gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  return texture;
}

export class PuppetRenderer {
  static async create(canvas, modelUrl) {
    const response = await fetch(modelUrl, { cache: "no-store" });
    if (!response.ok) throw new Error(`Model request failed: ${response.status}`);
    const model = await response.json();
    if (model.format !== "xiaojing-puppet" || model.version !== 1) {
      throw new Error("Unsupported Xiaojing model format");
    }
    const renderer = new PuppetRenderer(canvas, model, new URL(modelUrl, location.href));
    await renderer.initialize();
    return renderer;
  }

  constructor(canvas, model, modelUrl) {
    this.canvas = canvas;
    this.model = model;
    this.modelUrl = modelUrl;
    this.gl = canvas.getContext("webgl2", { alpha: true, antialias: true, premultipliedAlpha: true });
    if (!this.gl) throw new Error("This browser does not support WebGL2");
    this.layers = [];
    this.debugMesh = false;
    this.physics = { hair: 0, velocity: 0, skirt: 0, skirtVelocity: 0 };
    this.view = [...model.canvas.viewport];
  }

  async initialize() {
    const gl = this.gl;
    this.program = createProgram(gl);
    this.locations = {
      position: gl.getAttribLocation(this.program, "a_position"),
      uv: gl.getAttribLocation(this.program, "a_uv"),
      view: gl.getUniformLocation(this.program, "u_view"),
      opacity: gl.getUniformLocation(this.program, "u_opacity"),
      debug: gl.getUniformLocation(this.program, "u_debug"),
      clip: gl.getUniformLocation(this.program, "u_clip"),
      clipCenter: gl.getUniformLocation(this.program, "u_clip_center"),
      clipAxisX: gl.getUniformLocation(this.program, "u_clip_axis_x"),
      clipAxisY: gl.getUniformLocation(this.program, "u_clip_axis_y"),
    };
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);

    this.layers = await Promise.all(this.model.layers.map(async (definition) => {
      const vao = gl.createVertexArray();
      gl.bindVertexArray(vao);
      const positionBuffer = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, positionBuffer);
      gl.bufferData(gl.ARRAY_BUFFER, definition.mesh.positions.length * 4, gl.DYNAMIC_DRAW);
      gl.enableVertexAttribArray(this.locations.position);
      gl.vertexAttribPointer(this.locations.position, 2, gl.FLOAT, false, 0, 0);
      const uvBuffer = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, uvBuffer);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(definition.mesh.uvs), gl.STATIC_DRAW);
      gl.enableVertexAttribArray(this.locations.uv);
      gl.vertexAttribPointer(this.locations.uv, 2, gl.FLOAT, false, 0, 0);
      const indexBuffer = gl.createBuffer();
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, indexBuffer);
      const indices = new Uint16Array(definition.mesh.indices);
      gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, indices, gl.STATIC_DRAW);
      const wireBuffer = gl.createBuffer();
      const wires = lineIndices(definition.mesh);
      const textureUrl = new URL(definition.texture, this.modelUrl).href;
      const texture = await loadTexture(gl, textureUrl);
      return {
        definition, vao, positionBuffer, uvBuffer, indexBuffer, indices, wireBuffer, wires, texture,
        base: new Float32Array(definition.mesh.positions),
        deformed: new Float32Array(definition.mesh.positions.length),
      };
    }));
    gl.bindVertexArray(null);
    this.layerByRig = new Map(this.layers.map((layer) => [layer.definition.rig, layer]));
    this.resize();
  }

  resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const width = Math.max(1, Math.round(this.canvas.clientWidth * dpr));
    const height = Math.max(1, Math.round(this.canvas.clientHeight * dpr));
    if (this.canvas.width !== width || this.canvas.height !== height) {
      this.canvas.width = width;
      this.canvas.height = height;
    }
    this.gl.viewport(0, 0, width, height);
    const [left, top, right, bottom] = this.model.canvas.viewport;
    const modelWidth = right - left;
    const modelHeight = bottom - top;
    const modelAspect = modelWidth / modelHeight;
    const canvasAspect = width / height;
    let viewWidth = modelWidth;
    let viewHeight = modelHeight;
    if (canvasAspect > modelAspect) viewWidth = modelHeight * canvasAspect;
    else viewHeight = modelWidth / canvasAspect;
    this.view = [(left + right - viewWidth) / 2, (top + bottom - viewHeight) / 2, viewWidth, viewHeight];
  }

  updatePhysics(params, deltaSeconds) {
    const settings = this.model.behaviors.hairPhysics;
    const target = params.ParamAngleX / 30 + params.ParamHairSwayX;
    const acceleration = (target - this.physics.hair) * settings.frequency * settings.frequency;
    this.physics.velocity = (this.physics.velocity + acceleration * deltaSeconds) * Math.pow(settings.damping, deltaSeconds * 60);
    this.physics.hair += this.physics.velocity * deltaSeconds + (target - this.physics.hair) * settings.response;
    this.physics.hair = Math.max(-1.4, Math.min(1.4, this.physics.hair));
    const skirtSettings = this.model.behaviors.skirtPhysics;
    const skirtTarget = Math.max(-1.15, Math.min(1.15, params.ParamSkirtSway));
    const skirtAcceleration = (skirtTarget - this.physics.skirt)
      * skirtSettings.frequency * skirtSettings.frequency;
    this.physics.skirtVelocity = (this.physics.skirtVelocity + skirtAcceleration * deltaSeconds)
      * Math.pow(skirtSettings.damping, deltaSeconds * 60);
    this.physics.skirt += this.physics.skirtVelocity * deltaSeconds
      + (skirtTarget - this.physics.skirt) * skirtSettings.response;
    this.physics.skirt = Math.max(-1.2, Math.min(1.2, this.physics.skirt));
  }

  deform(layer, params) {
    const source = layer.base;
    const output = layer.deformed;
    const definition = layer.definition;
    const rig = definition.rig;
    const headPivot = this.model.anchors.head;
    const bodyPivot = this.model.anchors.body;
    const bodyInfluence = BODY_INFLUENCE[rig] ?? (HEAD_RIGS.has(rig) ? 1 : 0.35);
    const bodyRadians = (params.ParamBodyAngleZ * Math.PI / 180) * 0.75;
    const headRadians = params.ParamAngleZ * Math.PI / 180;
    const bbox = definition.bbox;
    const width = Math.max(1, bbox[2] - bbox[0]);
    const height = Math.max(1, bbox[3] - bbox[1]);
    const isHead = HEAD_RIGS.has(rig);
    const isNeckBridge = rig === "neck";
    const transformedHeadPivot = rotatePoint(headPivot[0], headPivot[1], bodyPivot, bodyRadians, 1);

    for (let index = 0; index < source.length; index += 2) {
      const baseX = source[index];
      const baseY = source[index + 1];
      let localX = baseX;
      let localY = baseY;

      // Facial features deform in head-local coordinates first. Applying these
      // after head rotation would squash them along the screen Y axis and pull
      // them away from their transformed eye/mouth anchors.
      if (rig.startsWith("eye_") || rig.startsWith("iris_")) {
        const side = rig.endsWith("_l") ? "L" : "R";
        const open = params[`ParamEye${side}Open`];
        const eyePivot = this.model.anchors[`eye${side}`];
        if (rig.startsWith("eye_white_")) {
          localY = eyePivot[1] + (localY - eyePivot[1]) * (0.04 + open * 0.96);
        } else if (rig.startsWith("eye_line_")) {
          localY = eyePivot[1] + (localY - eyePivot[1]) * (0.1 + open * 0.9);
        } else if (rig.startsWith("iris_")) {
          // Calibrate both pupils to their eye-white centers before applying
          // gaze; the supplied right iris is otherwise biased inward by ~2 px.
          const calibrationX = definition.authoredAlignment ? 0 : eyePivot[0] - definition.pivot[0];
          const calibrationY = definition.authoredAlignment ? 0 : eyePivot[1] - definition.pivot[1];
          localX += calibrationX + params.ParamEyeBallX * 2.0;
          localY += calibrationY + params.ParamEyeBallY * 0.85 * open;
        }
      }
      if (rig === "brow_l" || rig === "brow_r") {
        const value = params[rig === "brow_l" ? "ParamBrowLY" : "ParamBrowRY"];
        localY -= value * 3.4;
      }
      if (rig === "mouth") {
        const pivot = this.model.anchors.mouth;
        localX = pivot[0] + (localX - pivot[0]) * (1 + params.ParamMouthForm * 0.22);
        // The authored texture is already slightly open. Compress it at zero
        // input so quiet frames close, then expand it through a restrained
        // speaking range without pulling the painted mouth corners apart.
        const mouthScaleY = 0.78 + params.ParamMouthOpenY * 0.5;
        localY = pivot[1] + (localY - pivot[1]) * mouthScaleY;
      }
      if (rig === "skirt") {
        const vertical = Math.max(0, Math.min(1, (baseY - bbox[1]) / height));
        const hemWeight = vertical * vertical * (3 - 2 * vertical);
        const side = Math.max(-1, Math.min(1, (baseX - definition.pivot[0]) / (width * 0.5)));
        const sway = this.physics.skirt;
        const amplitude = this.model.behaviors.skirtPhysics.amplitude;
        localX += sway * amplitude * hemWeight;
        localX += side * Math.abs(sway) * 2.0 * hemWeight;
        localY += sway * side * 4.8 * hemWeight;
        localY -= Math.abs(sway) * (1 - Math.abs(side)) * 1.2 * hemWeight;
      }

      let [x, y] = rotatePoint(localX, localY, bodyPivot, bodyRadians, bodyInfluence);
      x += params.ParamBodyAngleX * 0.5 * bodyInfluence;

      if (rig === "body" || rig === "arm_l" || rig === "arm_r" || rig === "neck") {
        const breath = (params.ParamBreath - 0.5) * 2;
        const chestWeight = Math.max(0, 1 - Math.abs((baseY - bodyPivot[1]) / 250));
        x += (baseX - bodyPivot[0]) * breath * 0.014 * chestWeight;
        y -= breath * 2.6 * chestWeight;
      }

      // The neck bridges two parents: its upper vertices follow the head while
      // the lower vertices stay attached to the body/clothing collar.
      const neckHeadWeight = isNeckBridge
        ? Math.pow(Math.max(0, Math.min(1, (bbox[3] - baseY) / height)), 1.35)
        : 0;
      const headWeight = isHead ? 1 : neckHeadWeight;
      if (headWeight > 0) {
        [x, y] = rotatePoint(x, y, transformedHeadPivot, headRadians, headWeight);
        const xn = Math.max(-1, Math.min(1, (baseX - headPivot[0]) / 90));
        const yn = Math.max(-1, Math.min(1, (baseY - (headPivot[1] - 65)) / 120));
        const depth = rig === "hair_back" ? -0.18 : rig === "hair_front" ? 0.18 :
          (rig === "nose" || rig === "mouth" || rig.startsWith("iris")) ? 0.12 : 0;
        x += params.ParamAngleX * (0.12 + depth * 0.18 + (1 - xn * xn) * 0.055) * headWeight;
        y += params.ParamAngleX * xn * 0.045 * headWeight;
        y += params.ParamAngleY * (0.1 + (1 - yn * yn) * 0.035 + depth * 0.05) * headWeight;
        x -= params.ParamAngleY * xn * 0.018 * headWeight;
      }

      if (rig === "hair_back" || rig === "hair_front") {
        const vertical = Math.max(0, Math.min(1, (baseY - bbox[1]) / height));
        const weight = rig === "hair_back" ? vertical * vertical : Math.pow(vertical, 1.7) * 0.48;
        x += this.physics.hair * 17 * weight;
        y += Math.abs(this.physics.hair) * 2.2 * weight;
      }

      if (rig === "arm_l" || rig === "arm_r") {
        const sign = rig === "arm_l" ? 1 : -1;
        [x, y] = rotatePoint(
          x, y, [definition.pivot[0], bbox[1]], params.ParamArmSwing * sign * 0.035, 1
        );
      }

      // A small per-grid-column warp makes head turns true mesh deformation.
      if (headWeight > 0) {
        const localX = (baseX - bbox[0]) / width - 0.5;
        const localY = (baseY - bbox[1]) / height;
        x += Math.sin(localY * Math.PI) * localX * params.ParamAngleX * 0.055 * headWeight;
      }
      output[index] = x;
      output[index + 1] = y;
    }
    return output;
  }

  render(params, deltaSeconds) {
    this.resize();
    this.updatePhysics(params, Math.min(0.05, deltaSeconds));
    const gl = this.gl;
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.useProgram(this.program);
    gl.uniform4f(this.locations.view, ...this.view);
    for (const layer of this.layers) {
      const positions = this.deform(layer, params);
      gl.bindVertexArray(layer.vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, layer.positionBuffer);
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, positions);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, layer.texture);
      const rig = layer.definition.rig;
      let opacity = layer.definition.opacity;
      if (rig.startsWith("eye_white_") || rig.startsWith("iris_")) {
        const side = rig.endsWith("_l") ? "L" : "R";
        const open = params[`ParamEye${side}Open`];
        const revealLinear = Math.max(0, Math.min(1, (open - 0.08) / 0.22));
        const reveal = revealLinear * revealLinear * (3 - 2 * revealLinear);
        opacity *= reveal;
      }
      gl.uniform1f(this.locations.opacity, opacity);
      gl.uniform1i(this.locations.debug, 0);
      gl.uniform1i(this.locations.clip, 0);
      if (rig.startsWith("iris_")) {
        const side = rig.endsWith("_l") ? "l" : "r";
        const white = this.layerByRig.get(`eye_white_${side}`);
        const mesh = white.definition.mesh;
        const stride = mesh.columns + 1;
        const row = Math.round(mesh.rows / 2);
        const column = Math.round(mesh.columns / 2);
        const point = (vertex) => [white.deformed[vertex * 2], white.deformed[vertex * 2 + 1]];
        const left = point(row * stride);
        const right = point(row * stride + mesh.columns);
        const top = point(column);
        const bottom = point(mesh.rows * stride + column);
        const center = [
          (left[0] + right[0] + top[0] + bottom[0]) / 4,
          (left[1] + right[1] + top[1] + bottom[1]) / 4,
        ];
        gl.uniform1i(this.locations.clip, 1);
        gl.uniform2f(this.locations.clipCenter, center[0], center[1]);
        gl.uniform2f(this.locations.clipAxisX,
          (right[0] - left[0]) * 0.46, (right[1] - left[1]) * 0.46);
        gl.uniform2f(this.locations.clipAxisY,
          (bottom[0] - top[0]) * 0.43, (bottom[1] - top[1]) * 0.43);
      }
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, layer.indexBuffer);
      gl.drawElements(gl.TRIANGLES, layer.indices.length, gl.UNSIGNED_SHORT, 0);
      if (this.debugMesh) {
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, layer.wireBuffer);
        gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, layer.wires, gl.STATIC_DRAW);
        gl.uniform1i(this.locations.debug, 1);
        gl.drawElements(gl.LINES, layer.wires.length, gl.UNSIGNED_SHORT, 0);
      }
    }
    gl.bindVertexArray(null);
  }

  get stats() {
    return {
      layers: this.layers.length,
      vertices: this.layers.reduce((sum, layer) => sum + layer.base.length / 2, 0),
      triangles: this.layers.reduce((sum, layer) => sum + layer.indices.length / 3, 0),
    };
  }
}
