/* Radar scope: this week's uploads as contacts on a sweeping scope. The scene (rings, ticks, spokes, sweep,
   trail, clutter, cursor heat) is ported from the React Bits Radar scene shader (tilt 0, analytic pixel
   width, tone map in-pass). Contacts are drawn on a 2D layer so they can be hovered, labelled and opened.
   Prototype code. */
(() => {
  const VERT = "attribute vec2 p;void main(){gl_Position=vec4(p,0.,1.);}";
  const FRAG = `precision highp float;
uniform vec2 uCenter;uniform float uRadius,uSweep,uTrail,uTime,uIntro,uLight,uRings,uSpokes,uClutter;uniform vec3 uAccent,uLine;uniform vec3 uHeat;
const float TAU=6.28318531;
float hash(vec2 p){p=fract(p*vec2(123.34,456.21));p+=dot(p,p+45.32);return fract(p.x*p.y);}
float noise(vec2 p){vec2 i=floor(p),f=fract(p);vec2 u=f*f*(3.-2.*f);return mix(mix(hash(i),hash(i+vec2(1,0)),u.x),mix(hash(i+vec2(0,1)),hash(i+vec2(1,1)),u.x),u.y);}
float stroke(float d,float w){float h=max(w,1.)*.5;return clamp(h+.5-d,0.,1.)*min(w,1.);}
void main(){
 vec2 p=(gl_FragCoord.xy-uCenter)/uRadius;float r=length(p);float px=1./uRadius;
 if(r>1.12){gl_FragColor=vec4(0.);return;}
 float bearing=atan(p.x,p.y);float turn=fract(bearing/TAU+1.);float inside=1.-smoothstep(1.-px,1.+px,r);
 float rc=r*uRings;float ri=clamp(floor(rc+.5),1.,max(uRings-1.,1.));
 float rings=stroke(abs(rc-ri)/uRings/px,1.)*step(ri,uRings-.5);
 float arc=clamp(uIntro*(uRings+3.)-ri,0.,1.)*1.02;rings*=1.-smoothstep(arc-.01,arc,turn);
 float outer=stroke(abs(r-1.)/px,1.15);
 float tc=turn*180.;float ti=floor(tc+.5);float major=1.-step(.5,mod(ti,15.));float mid=1.-step(.5,mod(ti,5.));
 float tl=mix(mix(.016,.03,mid),.05,major);
 float tr=clamp((r-1.)/px+.5,0.,1.)*clamp((1.+tl-r)/px+.5,0.,1.);
 float ticks=stroke(abs(tc-ti)/180.*TAU*r/px,1.)*tr*mix(mix(.42,.7,mid),1.,major)*smoothstep(.55,.9,uIntro);
 float sc=turn*max(uSpokes,1.);float spokes=stroke(abs(sc-floor(sc+.5))/max(uSpokes,1.)*TAU*r/px,1.)*smoothstep(.05,.16,r)*inside;
 float hub=stroke(abs(r-.022)/px,1.);
 float grid=rings*.16+outer*.3+ticks*.26+(spokes*.07+hub*.22)*smoothstep(.35,.8,uIntro);
 float ahead=fract((bearing-uSweep)/TAU+.5)-.5;float behind=fract((uSweep-bearing)/TAU)*TAU;
 float edge=stroke(abs(ahead)*TAU*r/px,1.4)*smoothstep(0.,.04,r)*inside;
 float trail=exp(-behind/uTrail)*inside;float sweepIn=smoothstep(.45,1.,uIntro);trail*=sweepIn;edge*=sweepIn;
 float gt=pow(trail,.45);
 float returns=0.;
 if(uClutter>0.&&trail>.004){float rb=floor(r*110.);float cnt=max(8.,floor(rb*5.));float ab=floor(turn*cnt);
  float lp=floor(uTime/5.);vec2 drift=vec2(lp*.173,lp*.291);float w=noise(p*3.2+drift)*.65+noise(p*7.1-drift)*.35;
  float cl=smoothstep(.5,.78,w);float dens=uClutter*(.02+.3*cl)*(1.-smoothstep(.55,1.,r));vec2 seed=vec2(rb,ab)+lp*17.13;
  float sp=step(1.-dens,hash(seed));vec2 ib=vec2(fract(r*110.),fract(turn*cnt))-.5;sp*=(1.-smoothstep(.18,.5,length(ib)))*(.45+.55*hash(seed+7.7));
  returns=(sp*1.1+cl*.14*uClutter)*trail;}
 float heat=uHeat.z*exp(-dot(p-uHeat.xy,p-uHeat.xy)/.035);
 float lit=clamp(gt*.9+heat*.55,0.,1.);
 vec3 lc=mix(uLine,uAccent,lit);
 vec3 light=lc*grid*(1.+gt*3.+heat*2.4)+uAccent*(trail*.11*(.35+.65*smoothstep(0.,.6,r))+returns*.55)+mix(uAccent,vec3(1.),.3)*edge*1.3;
 if(uLight>.5){float pk=max(light.r,max(light.g,light.b));float a=clamp(1.-exp(-pk*2.2),0.,1.);vec3 hue=light/max(pk,.0001);
   gl_FragColor=vec4(hue*.55*a,a);}
 else{vec3 m=1.-exp(-light);gl_FragColor=vec4(m,max(m.r,max(m.g,m.b)));}
}`;
  const TAU = Math.PI * 2;
  const hash = (s) => { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return (h >>> 0) / 4294967295; };

  window.Scope = function Scope(host, opts) {
    const gl1 = document.createElement("canvas"), c2 = document.createElement("canvas"), tip = document.createElement("div");
    tip.className = "tip"; host.append(gl1, c2, tip);
    const ctx = c2.getContext("2d");
    const gl = gl1.getContext("webgl", { premultipliedAlpha: true, alpha: true, antialias: true });
    let prog = null, u = {}, raf = 0, t0 = performance.now(), intro = 0, sweep = 0, lastNow = 0;
    let W = 0, H = 0, R = 0, cx = 0, cy = 0, dpr = 1, theme = {}, hover = null, heat = { x: 0, y: 0, s: 0 };
    let contacts = [], sprites = {};
    const reduce = () => document.documentElement.dataset.motion === "off" || matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (gl) {
      const sh = (t, s) => { const o = gl.createShader(t); gl.shaderSource(o, s); gl.compileShader(o); if (!gl.getShaderParameter(o, gl.COMPILE_STATUS)) console.warn(gl.getShaderInfoLog(o)); return o; };
      prog = gl.createProgram(); gl.attachShader(prog, sh(gl.VERTEX_SHADER, VERT)); gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, FRAG));
      gl.bindAttribLocation(prog, 0, "p"); gl.linkProgram(prog);
      for (const n of ["uCenter", "uRadius", "uSweep", "uTrail", "uTime", "uIntro", "uLight", "uRings", "uSpokes", "uClutter", "uAccent", "uLine", "uHeat"]) u[n] = gl.getUniformLocation(prog, n);
      const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
      gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    }
    // Contacts: angle = day of the week (sector) + jitter, radius = how close to adoption.
    const days = opts.days, band = { test: [0.12, 0.3], alert: [0.08, 0.2], watch: [0.38, 0.64], ignore: [0.7, 0.96] };
    const maxLikes = Math.max(1, ...opts.items.map((v) => v.likes || 0));
    contacts = opts.items.map((v) => {
      const di = Math.max(0, days.indexOf(v.created)); const h = hash(v.id), h2 = hash(v.id + "r");
      const [a, b] = band[v.verdict] || band.ignore; const sig = Math.log1p(v.likes || 0) / Math.log1p(maxLikes);
      return { v, ang: (di + 0.12 + 0.76 * h) / days.length * TAU, r: b - (b - a) * (0.25 * h2 + 0.75 * sig), lit: 0 };
    });
    function makeSprites() {
      sprites = {};
      for (const k of ["test", "watch", "ignore", "alert", "current"]) {
        const s = document.createElement("canvas"), n = 40; s.width = s.height = n; const g = s.getContext("2d"); const col = k === "ignore" ? theme.mutedHex : theme.st[k];
        const grd = g.createRadialGradient(n / 2, n / 2, 0, n / 2, n / 2, n / 2); grd.addColorStop(0, col); grd.addColorStop(0.18, col);
        grd.addColorStop(0.35, col + (theme.light ? "55" : "66")); grd.addColorStop(1, col + "00"); g.fillStyle = grd; g.fillRect(0, 0, n, n); sprites[k] = s;
      }
    }
    function size() {
      const rect = host.getBoundingClientRect(); dpr = Math.min(devicePixelRatio || 1, 2);
      W = Math.max(1, rect.width); H = Math.max(1, rect.height);
      for (const c of [gl1, c2]) { c.width = Math.round(W * dpr); c.height = Math.round(H * dpr); }
      R = Math.min(W, H) / 2 - 27; cx = W / 2; cy = H / 2;
    }
    function hexToVec(h) { h = (h || "#000").trim().slice(1); if (h.length === 3) h = h.split("").map((c) => c + c).join(""); return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16) / 255); }
    function draw(now) {
      raf = 0;
      if (!host.isConnected) return;
      const dt = lastNow ? Math.min(0.05, (now - lastNow) / 1000) : 0.016; lastNow = now;
      const still = reduce();
      intro = still ? 1 : Math.min(1, intro + dt / 1.6);
      if (!still) sweep = (sweep + dt * TAU / 6 * (0.25 + 0.75 * Math.min(1, intro * 1.4))) % TAU; else sweep = 2.2;
      heat.s += ((hover || heat.inside ? 1 : 0) - heat.s) * Math.min(1, dt * 8);
      if (gl) {
        gl.viewport(0, 0, gl1.width, gl1.height); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT); gl.useProgram(prog);
        gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
        gl.uniform2f(u.uCenter, cx * dpr, (H - cy) * dpr); gl.uniform1f(u.uRadius, R * dpr); gl.uniform1f(u.uSweep, sweep);
        gl.uniform1f(u.uTrail, 0.55); gl.uniform1f(u.uTime, (now - t0) / 1000); gl.uniform1f(u.uIntro, intro); gl.uniform1f(u.uLight, theme.light ? 1 : 0);
        gl.uniform1f(u.uRings, 6); gl.uniform1f(u.uSpokes, days.length); gl.uniform1f(u.uClutter, theme.look === "aurora" ? 0.15 : 0.32);
        gl.uniform3fv(u.uAccent, hexToVec(theme.accent)); gl.uniform3fv(u.uLine, hexToVec(theme.line)); gl.uniform3f(u.uHeat, heat.x, heat.y, heat.s * 0.6);
        gl.drawArrays(gl.TRIANGLES, 0, 3);
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
      // day labels round the bezel, band labels up the north axis
      ctx.font = `600 10px ${theme.fontData}`; ctx.textAlign = "center"; ctx.textBaseline = "middle";
      days.forEach((d, i) => { const a = (i + 0.5) / days.length * TAU; const x = cx + Math.sin(a) * (R + 27), y = cy - Math.cos(a) * (R + 27);
        const today = opts.partial && i === days.length - 1; ctx.fillStyle = today ? theme.accent : theme.muted; ctx.globalAlpha = intro;
        ctx.fillText(today ? "TODAY" : new Date(d + "T12:00:00Z").toLocaleDateString("en-GB", { weekday: "short", day: "numeric" }).toUpperCase(), x, y); });
      ctx.globalAlpha = 0.9 * intro; ctx.textAlign = "left"; ctx.lineWidth = 4; ctx.strokeStyle = theme.surface; ctx.fillStyle = theme.text2;
      [["WORTH TESTING", 0.21], ["WATCHING", 0.51], ["IGNORED", 0.83]].forEach(([t, rr]) => { ctx.strokeText(t, cx + 7, cy - R * rr); ctx.fillText(t, cx + 7, cy - R * rr); });
      ctx.lineWidth = 1;
      // contacts with phosphor afterglow
      const labels = [];
      for (const c of contacts) {
        const behind = ((sweep - c.ang) % TAU + TAU) % TAU;
        const glow = still ? 0.85 : Math.max(0.22, Math.exp(-behind / (TAU * 0.42)));
        const vis = Math.min(1, intro * 1.6 - c.r * 0.6);
        if (vis <= 0) continue;
        const x = cx + Math.sin(c.ang) * c.r * R, y = cy - Math.cos(c.ang) * c.r * R; c.x = x; c.y = y;
        const k = c.v.verdict === "test" ? "test" : c.v.verdict === "watch" ? "watch" : c.v.verdict === "alert" ? "alert" : "ignore";
        const sz = (k === "test" ? 30 : k === "watch" ? 20 : 13) * (hover === c ? 1.5 : 1);
        ctx.globalAlpha = vis * (k === "ignore" ? Math.max(0.42, glow) * 0.8 : glow);
        if (theme.look === "riso") { ctx.fillStyle = theme.st[k]; const s = sz / 4.2; ctx.fillRect(x - s / 2, y - s / 2, s, s); ctx.globalAlpha *= 0.5; ctx.fillStyle = theme.accent2; ctx.fillRect(x - s / 2 + 1.5, y - s / 2 - 1, s, s); }
        else ctx.drawImage(sprites[k], x - sz / 2, y - sz / 2, sz, sz);
        if (k === "test" || hover === c) labels.push([c, x, y, k]);
      }
      ctx.globalAlpha = intro; ctx.font = `600 11px ${theme.fontUi}`;
      const placed = [];
      for (const [c, x, y, k] of labels) {
        const name = c.v.name.length > 26 ? c.v.name.slice(0, 25) + "…" : c.v.name; const right = x < cx; const w = ctx.measureText(name).width + 8;
        const lx = x + (right ? 22 : -22); let ly = y - 14;
        for (const dy of [0, -16, 16, -32, 32, -48, 48]) { const yy = y - 14 + dy; const bx = right ? [lx, yy - 9, lx + w, yy + 5] : [lx - w, yy - 9, lx, yy + 5];
          if (!placed.some((p) => bx[0] < p[2] && p[0] < bx[2] && bx[1] < p[3] && p[1] < bx[3])) { placed.push(bx); ly = yy; break; } }
        ctx.strokeStyle = theme.st[k]; ctx.globalAlpha = 0.7 * intro; ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(lx, ly); ctx.stroke();
        ctx.globalAlpha = intro; ctx.textAlign = right ? "left" : "right"; ctx.lineWidth = 4; ctx.strokeStyle = theme.surface; ctx.strokeText(name, lx + (right ? 4 : -4), ly);
        ctx.fillStyle = theme.text; ctx.fillText(name, lx + (right ? 4 : -4), ly); ctx.lineWidth = 1;
      }
      ctx.globalAlpha = 1;
      host.dataset.ready = "1";
      if (!still || intro < 1 || heat.s > 0.01) raf = requestAnimationFrame(draw);
    }
    const wake = () => { if (!raf) raf = requestAnimationFrame(draw); };
    function setTheme(t) { theme = t; makeSprites(); wake(); }
    host.addEventListener("pointermove", (e) => {
      const rect = host.getBoundingClientRect(); const x = e.clientX - rect.left, y = e.clientY - rect.top;
      heat.x = (x - cx) / R; heat.y = -(y - cy) / R; heat.inside = Math.hypot(heat.x, heat.y) < 1;
      let best = null, bd = 10; for (const c of contacts) { if (c.x == null) continue; const d = Math.hypot(c.x - x, c.y - y); if (d < bd) { bd = d; best = c; } }
      hover = best; host.style.cursor = best ? "pointer" : "default";
      if (best) { const v = best.v; tip.innerHTML = `<b>${opts.esc(v.id)}</b><span class="pill ${opts.cls(v.verdict)}"><i></i>${opts.label(v.verdict)}</span> <span class="muted">${opts.esc(opts.say((v.reasons || []).slice(-1)[0]))}</span>`;
        tip.style.opacity = 1; tip.style.left = Math.min(W - 290, x + 14) + "px"; tip.style.top = Math.max(0, y - 70) + "px"; }
      else tip.style.opacity = 0;
      wake();
    });
    host.addEventListener("pointerleave", () => { hover = null; heat.inside = false; tip.style.opacity = 0; wake(); });
    host.addEventListener("click", () => { if (hover) opts.open(hover.v.id); });
    new ResizeObserver(() => { size(); wake(); }).observe(host);
    document.addEventListener("visibilitychange", () => { lastNow = 0; wake(); });
    size();
    return { setTheme, wake, contacts: () => contacts.length };
  };
})();
