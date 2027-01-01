/* Low-precision positions of the sun, moon and planets, plus precession and the equatorial to horizon conversion.
   Good to a fraction of a degree (planets: Standish's Keplerian elements for 1800-2050; moon: Astronomical Almanac low-precision series). */
const SkyAstro=(function(){
const R=Math.PI/180,D=180/Math.PI;
const norm=a=>((a%360)+360)%360;
const jd=ms=>ms/86400000+2440587.5;
const cent=j=>(j-2451545)/36525;                       // Julian centuries since J2000
const obliq=T=>(23.439291-0.0130042*T)*R;              // mean obliquity of date, radians

// Rotation matrix taking J2000 equatorial vectors to the equinox of date (IAU 1976 precession).
function precMatrix(T){
  const z=(2306.2181*T+0.30188*T*T+0.017998*T*T*T)/3600*R, ze=(2306.2181*T+1.09468*T*T+0.018203*T*T*T)/3600*R,
        th=(2004.3109*T-0.42665*T*T-0.041833*T*T*T)/3600*R;
  const cz=Math.cos(z),sz=Math.sin(z),cze=Math.cos(ze),sze=Math.sin(ze),ct=Math.cos(th),st=Math.sin(th);
  return [[cze*ct*cz-sze*sz, -cze*ct*sz-sze*cz, -cze*st],
          [sze*ct*cz+cze*sz, -sze*ct*sz+cze*cz, -sze*st],
          [st*cz,            -st*sz,             ct]];
}
const vec=(ra,dec)=>[Math.cos(dec)*Math.cos(ra),Math.cos(dec)*Math.sin(ra),Math.sin(dec)];
const mul=(M,v)=>[M[0][0]*v[0]+M[0][1]*v[1]+M[0][2]*v[2],M[1][0]*v[0]+M[1][1]*v[1]+M[1][2]*v[2],M[2][0]*v[0]+M[2][1]*v[1]+M[2][2]*v[2]];
const radec=v=>({ra:norm(Math.atan2(v[1],v[0])*D),dec:Math.asin(Math.max(-1,Math.min(1,v[2]/Math.hypot(v[0],v[1],v[2]))))*D});
// J2000 (ra, dec in degrees) to the equinox of date, using a matrix from precMatrix
function precess(M,raDeg,decDeg){return radec(mul(M,vec(raDeg*R,decDeg*R)));}

// Greenwich mean sidereal time, degrees
const gmst=ms=>norm(280.46061837+360.98564736629*(jd(ms)-2451545));
// Equatorial (degrees, of date) to horizon: azimuth from north through east, altitude, degrees
function horizon(raDeg,decDeg,ms,latDeg,lonDeg){
  const H=(gmst(ms)+lonDeg-raDeg)*R,d=decDeg*R,p=latDeg*R;
  const sa=Math.sin(p)*Math.sin(d)+Math.cos(p)*Math.cos(d)*Math.cos(H);
  const alt=Math.asin(Math.max(-1,Math.min(1,sa)));
  const az=Math.atan2(-Math.cos(d)*Math.sin(H),Math.sin(d)*Math.cos(p)-Math.cos(d)*Math.sin(p)*Math.cos(H));
  return {az:norm(az*D),alt:alt*D};
}
// Ecliptic longitude/latitude (radians, of date) to equatorial (degrees)
function eclToEq(lam,bet,eps){
  const x=Math.cos(bet)*Math.cos(lam),y=Math.cos(bet)*Math.sin(lam)*Math.cos(eps)-Math.sin(bet)*Math.sin(eps),z=Math.cos(bet)*Math.sin(lam)*Math.sin(eps)+Math.sin(bet)*Math.cos(eps);
  return radec([x,y,z]);
}

function sun(ms){
  const n=jd(ms)-2451545,T=n/36525;
  const L=norm(280.46+0.9856474*n),g=norm(357.528+0.9856003*n)*R;
  const lam=(L+1.915*Math.sin(g)+0.02*Math.sin(2*g))*R;
  const p=eclToEq(lam,0,obliq(T));p.lam=norm(lam*D);p.dist=1.00014-0.01671*Math.cos(g)-0.00014*Math.cos(2*g);return p;
}

function moon(ms,latDeg,lonDeg){
  const T=cent(jd(ms)),s=(a,b)=>Math.sin((a+b*T)*R),c=(a,b)=>Math.cos((a+b*T)*R);
  const lam=(218.32+481267.881*T+6.29*s(135.0,477198.87)-1.27*s(259.3,-413335.36)+0.66*s(235.7,890534.22)+0.21*s(269.9,954397.74)-0.19*s(357.5,35999.05)-0.11*s(186.5,966404.03))*R;
  const bet=(5.13*s(93.3,483202.02)+0.28*s(228.2,960400.89)-0.28*s(318.3,6003.15)-0.17*s(217.6,-407332.21))*R;
  const par=(0.9508+0.0518*c(135.0,477198.87)+0.0095*c(259.3,-413335.36)+0.0078*c(235.7,890534.22)+0.0028*c(269.9,954397.74))*R;
  const eq=eclToEq(lam,bet,obliq(T)),sn=sun(ms);
  const elong=norm(lam*D-sn.lam);                       // 0 = new, 180 = full
  const out={ra:eq.ra,dec:eq.dec,lam:norm(lam*D),bet:bet*D,elong:elong,frac:(1-Math.cos(elong*R))/2,waxing:elong<180,parallax:par*D,distKm:6378.14/Math.sin(par)};
  if(latDeg!==undefined){                                // topocentric: the moon is close enough to shift by up to a degree
    const h=horizon(eq.ra,eq.dec,ms,latDeg,lonDeg);h.alt-=Math.asin(Math.sin(par)*Math.cos(h.alt*R))*D;out.h=h;
  }
  return out;
}

// Standish (JPL) Table 1 elements: [a, da, e, de, I, dI, L, dL, varpi, dvarpi, Omega, dOmega]  (per century)
const EL={
  Mercury:[0.38709927,0.00000037,0.20563593,0.00001906,7.00497902,-0.00594749,252.25032350,149472.67411175,77.45779628,0.16047689,48.33076593,-0.12534081],
  Venus:[0.72333566,0.00000390,0.00677672,-0.00004107,3.39467605,-0.00078890,181.97909950,58517.81538729,131.60246718,0.00268329,76.67984255,-0.27769418],
  Earth:[1.00000261,0.00000562,0.01671123,-0.00004392,-0.00001531,-0.01294668,100.46457166,35999.37244981,102.93768193,0.32327364,0,0],
  Mars:[1.52371034,0.00001847,0.09339410,0.00007882,1.84969142,-0.00813131,-4.55343205,19140.30268499,-23.94362959,0.44441088,49.55953891,-0.29257343],
  Jupiter:[5.20288700,-0.00011607,0.04838624,-0.00013253,1.30439695,-0.00183714,34.39644051,3034.74612775,14.72847983,0.21252668,100.47390909,0.20469106],
  Saturn:[9.53667594,-0.00125060,0.05386179,-0.00050991,2.48599187,0.00193609,49.95424423,1222.49362201,92.59887831,-0.41897216,113.66242448,-0.28867794],
  Uranus:[19.18916464,-0.00196176,0.04725744,-0.00004397,0.77263783,-0.00242939,313.23810451,428.48202785,170.95427630,0.40805281,74.01692503,0.04240589],
  Neptune:[30.06992276,0.00026291,0.00859048,0.00005105,1.77004347,0.00035372,-55.12002969,218.45945325,44.96476227,-0.32241464,131.78422574,-0.00508664]
};
function helio(name,T){                                  // heliocentric ecliptic J2000, AU
  const e=EL[name],a=e[0]+e[1]*T,ec=e[2]+e[3]*T,I=(e[4]+e[5]*T)*R,L=e[6]+e[7]*T,w=e[8]+e[9]*T,Om=(e[10]+e[11]*T)*R;
  const om=(w*R)-Om,M=norm(L-w)*R;
  let E=M+ec*Math.sin(M);                                // Kepler's equation
  for(let i=0;i<8;i++)E-=(E-ec*Math.sin(E)-M)/(1-ec*Math.cos(E));
  const xp=a*(Math.cos(E)-ec),yp=a*Math.sqrt(1-ec*ec)*Math.sin(E);
  const co=Math.cos(om),so=Math.sin(om),cO=Math.cos(Om),sO=Math.sin(Om),cI=Math.cos(I),sI=Math.sin(I);
  return [(co*cO-so*sO*cI)*xp+(-so*cO-co*sO*cI)*yp,(co*sO+so*cO*cI)*xp+(-so*sO+co*cO*cI)*yp,(so*sI)*xp+(co*sI)*yp];
}
const EPS2000=23.43929111*R;
const MAG={Mercury:0,Venus:-4,Mars:0.6,Jupiter:-2.2,Saturn:0.7,Uranus:5.7,Neptune:7.8};
// Geocentric RA/Dec of date (degrees) for each planet
function planets(ms){
  const T=cent(jd(ms)),M=precMatrix(T),E=helio("Earth",T),out={};
  const ce=Math.cos(EPS2000),se=Math.sin(EPS2000);
  for(const n of Object.keys(MAG)){
    const P=helio(n,T),g=[P[0]-E[0],P[1]-E[1],P[2]-E[2]];
    const eq=[g[0],g[1]*ce-g[2]*se,g[1]*se+g[2]*ce];      // ecliptic J2000 to equatorial J2000
    const r=radec(mul(M,eq));r.mag=MAG[n];r.dist=Math.hypot(g[0],g[1],g[2]);out[n]=r;
  }
  return out;
}
function earthSun(ms,moonLam,moonBet,moonKm){                 // heliocentric position of the Earth's centre (AU, ecliptic J2000) and its distance
  const T=cent(jd(ms)),E=helio("Earth",T);
  if(moonLam!==undefined){
    const lam=(moonLam-1.3969713*T)*R,bet=moonBet*R,d=moonKm/149597870.7/82.3;
    E[0]-=d*Math.cos(bet)*Math.cos(lam);E[1]-=d*Math.cos(bet)*Math.sin(lam);E[2]-=d*Math.sin(bet);
  }
  return {v:E,r:Math.hypot(E[0],E[1],E[2])};
}
return {R,D,norm,jd,helio,earthSun,precMatrix,precess,horizon,sun,moon,planets,gmst,obliq,cent,eclToEq};
})();
if(typeof module!=="undefined")module.exports=SkyAstro;
