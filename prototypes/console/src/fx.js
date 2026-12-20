/* Background shaders: one per look, printed through the look's own inks. Pauses when hidden; one still frame
   under reduced motion. Instrument and Riso draw at half resolution with crisp cells. Prototype code. */
(() => {
  const VERT = "attribute vec2 p;void main(){gl_Position=vec4(p,0.,1.);}";
  const HEAD = `precision highp float;uniform vec2 uRes;uniform float uTime;uniform vec2 uMouse;uniform vec3 uInk1,uInk2,uInk3,uBg;uniform float uLight;
float hash(vec2 p){p=fract(p*vec2(123.34,456.21));p+=dot(p,p+45.32);return fract(p.x*p.y);}
float vnoise(vec2 p){vec2 i=floor(p),f=fract(p);vec2 u=f*f*(3.-2.*f);return mix(mix(hash(i),hash(i+vec2(1,0)),u.x),mix(hash(i+vec2(0,1)),hash(i+vec2(1,1)),u.x),u.y);}
float bayer2(vec2 a){a=floor(a);return fract(a.x/2.+a.y*a.y*.75);}
float bayer4(vec2 a){return bayer2(.5*a)*.25+bayer2(a);}
`;
  // Instrument: a dithered field. Dot grid, a slow scan band, a sweep glow from the corner.
  const INSTRUMENT = HEAD + `void main(){vec2 fc=gl_FragCoord.xy;vec2 uv=fc/uRes;float asp=uRes.x/uRes.y;
  vec2 q=vec2(uv.x*asp,uv.y);
  float clouds=vnoise(q*2.2+vec2(uTime*.015,-uTime*.01))*.6+vnoise(q*5.1-uTime*.02)*.4;
  float scan=exp(-pow((fract(uv.y+uTime*.035)-.5)*9.,2.));
  vec2 c=vec2(1.02*asp,1.06);float r=length(q-c);float ang=atan(q.y-c.y,q.x-c.x);
  float sweep=pow(max(0.,cos(ang*1.-uTime*.35)),18.)*smoothstep(1.6,.2,r);
  float rings=smoothstep(.012,0.,abs(fract(r*5.)-.5)-.48)*smoothstep(1.7,.3,r);
  vec2 g=mod(fc,10.);float dotg=step(length(g-5.),.9);
  float vig=smoothstep(1.3,.15,length((uv-vec2(.62,.42))*vec2(asp*.8,1.)));
  float I=(clouds*.05+scan*.035+sweep*.11+rings*.05)*vig+dotg*.05*vig;
  float m=distance(uv*vec2(asp,1.),uMouse*vec2(asp,1.));I+=exp(-m*m*18.)*.05;
  float lv=floor(I*12.+bayer4(fc))/12.;
  vec3 ink=mix(uInk1,uInk3,smoothstep(.2,.9,uv.x+clouds*.3));
  vec3 col=uLight>.5?mix(uBg,ink,clamp(lv*1.35,0.,1.)):uBg+ink*lv;
  gl_FragColor=vec4(col,1.);}`;
  // Riso: two ink screens at 15 and 75 degrees, dot size from a drifting noise field, slightly misregistered.
  const RISO = HEAD + `float screen(vec2 fc,float ang,float cell,float v){float s=sin(ang),c=cos(ang);vec2 p=mat2(c,-s,s,c)*fc;vec2 g=mod(p,cell)-cell*.5;float rr=sqrt(max(v,0.))*cell*.52;return smoothstep(rr+.8,rr-.8,length(g));}
void main(){vec2 fc=gl_FragCoord.xy;vec2 uv=fc/uRes;float asp=uRes.x/uRes.y;vec2 q=vec2(uv.x*asp,uv.y);
  float n1=vnoise(q*1.7+vec2(uTime*.012,uTime*.008))*.65+vnoise(q*4.3-uTime*.01)*.35;
  float n2=vnoise(q*1.5+vec2(-uTime*.01,uTime*.013)+7.3)*.65+vnoise(q*3.7+uTime*.012+2.1)*.35;
  float a=smoothstep(.48,.86,n1)*.62;float b=smoothstep(.5,.88,n2)*.55;
  float m=distance(q,uMouse*vec2(asp,1.));a+=exp(-m*m*10.)*.18;
  float d1=screen(fc,.2618,7.,a);float d2=screen(fc+vec2(1.5,-1.),1.309,7.,b);
  vec3 col;
  if(uLight>.5){col=uBg*mix(vec3(1.),uInk1,d1*.34)*mix(vec3(1.),uInk2,d2*.26);}
  else{col=uBg+uInk1*d1*.24+uInk2*d2*.22;}
  gl_FragColor=vec4(col,1.);}`;
  // Aurora: SoftAurora's 3D gradient-noise bands (React Bits), three inks, slow flow.
  const AURORA = HEAD + `vec3 gh(vec3 p){p=vec3(dot(p,vec3(127.1,311.7,234.6)),dot(p,vec3(269.5,183.3,198.3)),dot(p,vec3(169.5,283.3,156.9)));vec3 h=fract(sin(p)*43758.5453123);float ph=acos(2.*h.x-1.);float th=6.28318*h.y;return vec3(cos(th)*sin(ph),sin(th)*cos(ph),cos(ph));}
float qs(float t){return t*t*t*(t*(t*6.-15.)+10.);}
float perlin(vec3 P){vec3 f=floor(P),c=f+1.,r=P-f;
 float d000=dot(gh(f),r),d100=dot(gh(vec3(c.x,f.y,f.z)),r-vec3(1,0,0)),d010=dot(gh(vec3(f.x,c.y,f.z)),r-vec3(0,1,0)),d110=dot(gh(vec3(c.x,c.y,f.z)),r-vec3(1,1,0));
 float d001=dot(gh(vec3(f.x,f.y,c.z)),r-vec3(0,0,1)),d101=dot(gh(vec3(c.x,f.y,c.z)),r-vec3(1,0,1)),d011=dot(gh(vec3(f.x,c.y,c.z)),r-vec3(0,1,1)),d111=dot(gh(c),r-vec3(1,1,1));
 vec3 s=vec3(qs(r.x),qs(r.y),qs(r.z));return mix(mix(mix(d000,d100,s.x),mix(d010,d110,s.x),s.y),mix(mix(d001,d101,s.x),mix(d011,d111,s.x),s.y),s.z);}
float band(vec2 uv,float t,float h,float spread){float n=0.,amp=1.,fr=1.6;for(int i=0;i<3;i++){n+=perlin(vec3(uv*fr,t))*amp;amp*=.55;fr*=2.;}
 float y=uv.y*10.-h*10.;return .3*exp(spread*(1.-1.1*abs(n*2.2+y)));}
void main(){vec2 uv=gl_FragCoord.xy/uRes;float asp=uRes.x/uRes.y;vec2 p=vec2(uv.x*asp,uv.y);float t=uTime*.06;
 float bend=(uMouse.x-.5)*.08;
 float g1=band(p+vec2(t*.4,0.),t,.62+bend,1.4);float g2=band(p*1.3+vec2(-t*.3,.3),t+3.,.4-bend,1.6);
 vec3 c1=mix(uInk1,uInk2,smoothstep(.0,1.,uv.x));vec3 c2=mix(uInk3,uInk1,smoothstep(.2,1.,uv.x));
 vec3 light=c1*min(g1,1.4)*.55+c2*min(g2,1.4)*.35;
 vec3 col=uLight>.5?mix(uBg,uBg*.6+light*.95,clamp(length(light)*.9,0.,.7)):uBg+light*.95;
 float gr=hash(gl_FragCoord.xy+fract(uTime)*91.)-.5;col+=gr*.012;
 gl_FragColor=vec4(col,1.);}`;
  const SRC = { instrument: INSTRUMENT, riso: RISO, aurora: AURORA };
  const SCALE = { instrument: 0.5, riso: 0.5, aurora: 0.5 };

  let canvas, gl, buf, progs = {}, look = "instrument", inks = null, light = false, raf = 0, t0 = performance.now(), last = 0;
  let mouse = [0.6, 0.6], motion = true, lost = false;
  const reduce = () => !motion || matchMedia("(prefers-reduced-motion: reduce)").matches;
  const hex = (h) => { h = h.trim(); if (h.startsWith("#")) { const n = h.length === 4 ? h.slice(1).split("").map((c) => c + c).join("") : h.slice(1, 7);
      return [0, 2, 4].map((i) => parseInt(n.slice(i, i + 2), 16) / 255); }
    const m = h.match(/[\d.]+/g); return m ? m.slice(0, 3).map((v) => +v / 255) : [0, 0, 0]; };

  function compile(src) {
    const sh = (type, s) => { const o = gl.createShader(type); gl.shaderSource(o, s); gl.compileShader(o);
      if (!gl.getShaderParameter(o, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(o)); return o; };
    const p = gl.createProgram(); gl.attachShader(p, sh(gl.VERTEX_SHADER, VERT)); gl.attachShader(p, sh(gl.FRAGMENT_SHADER, src));
    gl.bindAttribLocation(p, 0, "p"); gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    const u = {}; for (const n of ["uRes", "uTime", "uMouse", "uInk1", "uInk2", "uInk3", "uBg", "uLight"]) u[n] = gl.getUniformLocation(p, n);
    return { p, u };
  }
  function init() {
    gl = canvas.getContext("webgl", { antialias: false, alpha: false, preserveDrawingBuffer: false, powerPreference: "low-power" });
    if (!gl) return fallback();
    buf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    progs = {};
    canvas.style.background = "";
    return true;
  }
  function fallback() {
    canvas.style.background = "radial-gradient(1200px 700px at 80% 10%, color-mix(in srgb, var(--accent) 14%, transparent), transparent 60%), var(--bg)";
    window.__fx = { ok: false };
    return false;
  }
  function resize() {
    const s = SCALE[look] || 0.5;
    const w = Math.max(1, Math.round(innerWidth * s)), h = Math.max(1, Math.round(innerHeight * s));
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  }
  function frame(now) {
    raf = 0;
    if (!gl || lost || document.hidden) return;
    if (now - last < 32 && !reduce()) { raf = requestAnimationFrame(frame); return; }
    last = now;
    let prog = progs[look];
    try { if (!prog) prog = progs[look] = compile(SRC[look]); } catch (e) { console.warn("fx", e.message); fallback(); return; }
    resize();
    gl.viewport(0, 0, canvas.width, canvas.height); gl.useProgram(prog.p);
    const t = reduce() ? 42 : (now - t0) / 1000;
    gl.uniform2f(prog.u.uRes, canvas.width, canvas.height); gl.uniform1f(prog.u.uTime, t);
    gl.uniform2f(prog.u.uMouse, mouse[0], mouse[1]); gl.uniform1f(prog.u.uLight, light ? 1 : 0);
    gl.uniform3fv(prog.u.uInk1, inks.ink1); gl.uniform3fv(prog.u.uInk2, inks.ink2); gl.uniform3fv(prog.u.uInk3, inks.ink3); gl.uniform3fv(prog.u.uBg, inks.bg);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    window.__fx = { ok: true, look, frames: (window.__fx?.frames || 0) + 1 };
    if (!reduce()) raf = requestAnimationFrame(frame);
  }
  const wake = () => { if (!raf) raf = requestAnimationFrame(frame); };
  window.FX = {
    start(el) {
      canvas = el; init();
      canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); lost = true; fallback(); });
      canvas.addEventListener("webglcontextrestored", () => { lost = false; init(); wake(); });
      addEventListener("resize", wake); document.addEventListener("visibilitychange", () => { last = 0; wake(); });
      addEventListener("pointermove", (e) => { mouse = [e.clientX / innerWidth, 1 - e.clientY / innerHeight]; }, { passive: true });
    },
    theme(nextLook, cs, isLight) {
      look = nextLook; light = isLight;
      inks = { ink1: hex(cs.getPropertyValue("--ink1")), ink2: hex(cs.getPropertyValue("--ink2")), ink3: hex(cs.getPropertyValue("--ink3")), bg: hex(cs.getPropertyValue("--bg")) };
      last = 0; wake();
    },
    motion(on) { motion = on; last = 0; wake(); },
  };
})();
