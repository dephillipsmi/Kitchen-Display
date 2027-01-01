/* Upcoming astronomical events, worked out from the clock and the house position (no data feed):
   moon phases and perigee/apogee, the Moon and planets passing each other and bright stars, planet meetings, oppositions,
   greatest elongations, retrograde turns, Earth's perihelion/aphelion, equinoxes/solstices, eclipses, meteor showers.
   Times are good to a few minutes to an hour; separations to a fraction of a degree. Needs sky-astro.js (SkyAstro). */
const SkyEvents=(function(A){
const R=A.R,D=A.D,HOUR=3600000,DAY=86400000;
const fmtDeg=(x,d)=>x.toFixed(d===undefined?1:d);

// Meteor showers (IMO working list): nominal peak month/day, typical peak rate (ZHR), and the best time to watch.
const SHOWERS=[
  {n:"Quadrantid",m:1,d:4,zhr:110,note:"Best in the hours before dawn; the peak is sharp and short, so the exact night matters."},
  {n:"Lyrid",m:4,d:22,zhr:18,note:"Best after midnight."},
  {n:"Eta Aquariid",m:5,d:6,zhr:50,note:"Best before dawn, low in the east (Halley's Comet debris)."},
  {n:"Southern Delta Aquariid",m:7,d:30,zhr:25,note:"Best after midnight."},
  {n:"Perseid",m:8,d:12,zhr:100,note:"Best after midnight; often the year's best show."},
  {n:"Draconid",m:10,d:8,zhr:10,note:"Best in the evening; usually weak, with rare outbursts."},
  {n:"Orionid",m:10,d:21,zhr:20,note:"Best after midnight (Halley's Comet debris)."},
  {n:"Southern Taurid",m:11,d:5,zhr:5,note:"Few but slow, bright fireballs."},
  {n:"Northern Taurid",m:11,d:12,zhr:5,note:"Few but slow, bright fireballs."},
  {n:"Leonid",m:11,d:17,zhr:15,note:"Best after midnight; fast meteors, sometimes bright."},
  {n:"Geminid",m:12,d:14,zhr:150,note:"Best around 2 a.m.; usually the richest shower of the year."},
  {n:"Ursid",m:12,d:22,zhr:10,note:"Best before dawn; low rates."}
];
// Bright stars near the ecliptic that the Moon and planets pass, J2000 RA/Dec in degrees
const STARS=[["Regulus",152.0929,11.9672],["Spica",201.2983,-11.1613],["Antares",247.3519,-26.4320],["Aldebaran",68.9802,16.5093],
             ["Pollux",116.3289,28.0262],["the Pleiades",56.75,24.12],["the Beehive Cluster",130.1,19.67]];
const PLANETS=["Mercury","Venus","Mars","Jupiter","Saturn"];           // naked-eye planets
const FAINT=["Uranus","Neptune"];

const eclLonOf=(ra,dec,eps)=>A.norm(Math.atan2(Math.sin(ra*R)*Math.cos(eps)+Math.tan(dec*R)*Math.sin(eps),Math.cos(ra*R))*D);
const sepEq=(r1,d1,r2,d2)=>{const c=Math.sin(d1*R)*Math.sin(d2*R)+Math.cos(d1*R)*Math.cos(d2*R)*Math.cos((r1-r2)*R);return Math.acos(Math.max(-1,Math.min(1,c)))*D;};
const sepHor=(a)=>{const c=Math.sin(a[0].alt*R)*Math.sin(a[1].alt*R)+Math.cos(a[0].alt*R)*Math.cos(a[1].alt*R)*Math.cos((a[0].az-a[1].az)*R);return Math.acos(Math.max(-1,Math.min(1,c)))*D;};
const unwrap=(p,c)=>{let d=c-p;while(d>180)d-=360;while(d<-180)d+=360;return d;};
// vertex of the parabola through three equally spaced samples: returns {dt (in steps, -0.5..0.5), v}
function vertex(a,b,c){const den=a-2*b+c;if(Math.abs(den)<1e-12)return{dt:0,v:b};const dt=0.5*(a-c)/den;return{dt:Math.max(-1,Math.min(1,dt)),v:b-0.25*(a-c)*dt};}
const localMin=(y,i)=>i>0&&i<y.length-1&&y[i]<y[i-1]&&y[i]<=y[i+1];
const localMax=(y,i)=>i>0&&i<y.length-1&&y[i]>y[i-1]&&y[i]>=y[i+1];
const compass=a=>["N","NE","E","SE","S","SW","W","NW"][Math.round(A.norm(a)/45)%8];

function find(t0,days,lat,lon){
  const t1=t0+days*DAY,pad=3*HOUR,ts=[];
  for(let t=t0-pad;t<=t1+pad;t+=HOUR)ts.push(t);
  const N=ts.length,Mx=A.precMatrix(A.cent(A.jd(t0)));
  const stars=STARS.map(s=>{const p=A.precess(Mx,s[1],s[2]);return{n:s[0],ra:p.ra,dec:p.dec};});
  // hourly samples
  const S=ts.map(t=>{
    const T=A.cent(A.jd(t)),eps=A.obliq(T),sn=A.sun(t),mn=A.moon(t,lat,lon),pl=A.planets(t);
    const o={t,eps,sun:sn,moon:mn,pl,rsun:A.earthSun(t,mn.lam,mn.bet,mn.distKm).r};
    o.plLam={};o.elong={};
    for(const n of PLANETS.concat(FAINT)){o.plLam[n]=eclLonOf(pl[n].ra,pl[n].dec,eps);o.elong[n]=sepEq(pl[n].ra,pl[n].dec,sn.ra,sn.dec);}
    o.horP={};for(const n of PLANETS)o.horP[n]=A.horizon(pl[n].ra,pl[n].dec,t,lat,lon);
    return o;});
  const ev=[],inWin=t=>t>=t0&&t<=t1;
  const add=(t,title,detail,kind,extra)=>{if(inWin(t))ev.push(Object.assign({t,title,detail,kind},extra||{}));};

  // ---- Moon phases (and eclipse checks at new and full moon)
  let E=[S[0].moon.elong];for(let i=1;i<N;i++)E.push(E[i-1]+unwrap(E[i-1],E[i-1]+unwrap(E[i-1]%360,S[i].moon.elong)));
  // the unwrapped series above grows steadily; find each 90-degree crossing
  for(let i=0;i<N-1;i++){
    const a=Math.floor(E[i]/90),b=Math.floor(E[i+1]/90);
    if(b>a){
      const target=b*90,f=(target-E[i])/(E[i+1]-E[i]),t=S[i].t+f*HOUR,k=((b%4)+4)%4;
      const names=["New Moon","First Quarter Moon","Full Moon","Last Quarter Moon"];
      const mm=A.moon(t,lat,lon);let detail="";
      if(k===2&&mm.distKm<361500)detail="A supermoon: full close to its nearest point to Earth ("+Math.round(mm.distKm/1000)+",000 km away), so it looks a little bigger and brighter.";
      else if(k===2)detail="Rises around sunset, and is up all night.";
      else if(k===0)detail="The sky is darkest for faint objects around now.";
      else if(k===1)detail="Half lit; up in the evening, sets around midnight.";
      else detail="Half lit; rises around midnight and is up in the morning sky.";
      add(t,names[k],detail,"moon",{phase:k});
      if(k===0||k===2)eclipseCheck(t,k===0);
    }
  }
  // ---- Moon perigee and apogee
  const dm=S.map(o=>o.moon.distKm);
  for(let i=1;i<N-1;i++){
    if(localMin(dm,i)){const v=vertex(dm[i-1],dm[i],dm[i+1]);add(S[i].t+v.dt*HOUR,"Moon at perigee","Closest to Earth this month, "+Math.round(v.v/1000)+",000 km away.","moon");}
    else if(localMax(dm,i)){const v=vertex(dm[i-1],dm[i],dm[i+1]);add(S[i].t+v.dt*HOUR,"Moon at apogee","Farthest from Earth this month, "+Math.round(v.v/1000)+",000 km away.","moon");}
  }
  // ---- Earth's perihelion / aphelion
  const rs=S.map(o=>o.rsun);
  for(let i=1;i<N-1;i++){
    if(localMin(rs,i)){const v=vertex(rs[i-1],rs[i],rs[i+1]);add(S[i].t+v.dt*HOUR,"Earth at perihelion","Earth is closest to the Sun, "+fmtDeg(v.v*149.598,1)+" million km away. It is mid-winter here because of the tilt, not the distance.","earth");}
    else if(localMax(rs,i)){const v=vertex(rs[i-1],rs[i],rs[i+1]);add(S[i].t+v.dt*HOUR,"Earth at aphelion","Earth is farthest from the Sun, "+fmtDeg(v.v*149.598,1)+" million km away.","earth");}
  }
  // ---- Equinoxes and solstices (the Sun's ecliptic longitude passes a multiple of 90 degrees)
  for(let i=0;i<N-1;i++){
    const a=S[i].sun.lam,b=a+unwrap(a,S[i+1].sun.lam),ka=Math.floor(a/90),kb=Math.floor(b/90);
    if(kb>ka){const k=((kb%4)+4)%4,f=(kb*90-a)/(b-a);
      const nm=["March equinox","June solstice","September equinox","December solstice"][k];
      const det=["Spring begins in the northern hemisphere; day and night are equal.","Summer begins in the north: the longest day of the year here.","Autumn begins in the north; day and night are equal.","Winter begins in the north: the shortest day of the year here."][k];
      add(S[i].t+f*HOUR,nm,det,"earth");}
  }
  // ---- Planet phenomena: greatest elongation, conjunction with the Sun, opposition, retrograde turns
  for(const n of PLANETS.concat(FAINT)){
    const inner=n==="Mercury"||n==="Venus",el=S.map(o=>o.elong[n]),
          diff=S.map(o=>A.norm(o.plLam[n]-o.sun.lam));             // 0..360, planet's ecliptic longitude minus the Sun's
    for(let i=1;i<N-1;i++){
      if(inner&&localMax(el,i)){const v=vertex(el[i-1],el[i],el[i+1]),east=diff[i]<180;
        add(S[i].t+v.dt*HOUR,n+" at greatest "+(east?"eastern":"western")+" elongation",
          fmtDeg(v.v,0)+"° from the Sun, its farthest this time round: "+(east?"best seen low in the west after sunset.":"best seen low in the east before sunrise."),"planet",{planet:n});}
    }
    for(let i=0;i<N-1;i++){
      const c0=((diff[i]+180)%360)-180,c1=((diff[i+1]+180)%360)-180;            // signed longitude difference, -180..180, zero at conjunction
      if(c0*c1<0&&Math.abs(c0)<90){                                              // conjunction with the Sun
        const t=S[i].t+Math.abs(c0)/(Math.abs(c0)+Math.abs(c1))*HOUR;
        if(inner){const inf=S[i].pl[n].dist<S[i].rsun;
          add(t,n+" at "+(inf?"inferior":"superior")+" conjunction","Passes "+(inf?"between Earth and the Sun":"behind the Sun")+", lost in the glare for a few weeks.","planet",{planet:n});}
        else add(t,n+" in conjunction with the Sun","Behind the Sun and not visible for now.","planet",{planet:n});
      }
      const o0=diff[i]-180,o1=diff[i+1]-180;                                     // zero at opposition
      if(!inner&&o0*o1<0&&Math.abs(o0)<90){
        const t=S[i].t+Math.abs(o0)/(Math.abs(o0)+Math.abs(o1))*HOUR,big=["Mars","Jupiter","Saturn"].includes(n);
        add(t,n+" at opposition",big?"Opposite the Sun: rises at sunset, up all night, and at its brightest and closest for the year.":"Opposite the Sun and up all night, but it needs binoculars or a telescope.","planet",{planet:n});
      }
    }
    for(let i=1;i<N-1;i++){                                              // stationary points: motion in longitude changes sign
      const d0=unwrap(S[i-1].plLam[n],S[i].plLam[n]),d1=unwrap(S[i].plLam[n],S[i+1].plLam[n]);
      if(d0>0&&d1<=0)add(S[i].t,n+" turns retrograde","Stops moving eastward among the stars and starts to drift west for a few months.","planet",{planet:n});
      if(d0<0&&d1>=0)add(S[i].t,n+" turns direct","Ends its westward (retrograde) loop and resumes moving eastward among the stars.","planet",{planet:n});
    }
  }
  // ---- Closest approaches: Moon and planets, Moon and stars, planets to each other, planets to stars
  const horOf=(o,n)=>n in o.horP?o.horP[n]:null;
  const seriesMoonPlanet=n=>S.map(o=>sepHor([o.moon.h,o.horP[n]]));
  for(const n of PLANETS){
    const y=seriesMoonPlanet(n);
    for(let i=1;i<N-1;i++)if(localMin(y,i)&&y[i]<5){
      const v=vertex(y[i-1],y[i],y[i+1]),t=S[i].t+v.dt*HOUR,o=S[i],h=o.moon.h,sunUp=A.horizon(o.sun.ra,o.sun.dec,t,lat,lon).alt>0;
      const lowSun=o.elong[n]<12;
      let detail="The Moon passes "+fmtDeg(v.v,1)+"° from "+n+" as seen from here";
      detail+=h.alt>0?(sunUp?", but in daylight.":", about "+Math.round(h.alt)+"° up in the "+compass(h.az)+".")
                     :". The Moon is below your horizon then; look the evening before or after.";
      if(lowSun)detail+=" "+n+" is too close to the Sun to see.";
      add(t,"Moon near "+n,detail,"conj",{planet:n});
    }
  }
  for(const st of stars){
    const y=S.map(o=>sepHor([o.moon.h,A.horizon(st.ra,st.dec,o.t,lat,lon)]));
    for(let i=1;i<N-1;i++)if(localMin(y,i)&&y[i]<3){
      const v=vertex(y[i-1],y[i],y[i+1]),t=S[i].t+v.dt*HOUR,h=S[i].moon.h;
      add(t,"Moon near "+st.n,"The Moon passes "+fmtDeg(v.v,1)+"° from "+st.n+(v.v<0.7?" (close enough that the Moon may cover it from some parts of the world)":"")+(h.alt>0?(A.horizon(S[i].sun.ra,S[i].sun.dec,t,lat,lon).alt>0?", but in daylight, about "+Math.round(h.alt)+"° up in the "+compass(h.az)+". Look for it the evening before or after.":", about "+Math.round(h.alt)+"° up in the "+compass(h.az)+"."):". It is below your horizon then; look the evening before or after."),"conj");
    }
    for(const n of PLANETS){
      const y2=S.map(o=>sepEq(o.pl[n].ra,o.pl[n].dec,st.ra,st.dec));
      for(let i=1;i<N-1;i++)if(localMin(y2,i)&&y2[i]<2){
        const v=vertex(y2[i-1],y2[i],y2[i+1]);
        add(S[i].t+v.dt*HOUR,n+" near "+st.n,n+" passes "+fmtDeg(v.v,1)+"° from "+st.n+(S[i].elong[n]<15?", but it is too close to the Sun to see.":"."),"planet",{planet:n});
      }
    }
  }
  for(let a=0;a<PLANETS.length;a++)for(let b=a+1;b<PLANETS.length;b++){
    const na=PLANETS[a],nb=PLANETS[b],y=S.map(o=>sepEq(o.pl[na].ra,o.pl[na].dec,o.pl[nb].ra,o.pl[nb].dec));
    for(let i=1;i<N-1;i++)if(localMin(y,i)&&y[i]<3){
      const v=vertex(y[i-1],y[i],y[i+1]),o=S[i],lo=Math.min(o.elong[na],o.elong[nb]);
      const east=A.norm(o.plLam[na]-o.sun.lam)<180;
      add(o.t+v.dt*HOUR,na+" and "+nb+" close together","The two planets are "+fmtDeg(v.v,1)+"° apart"+(lo<15?", but too close to the Sun to see.":east?": look low in the west after sunset.":": look low in the east before sunrise."),"planet");
    }
  }

  // ---- Eclipses (checked at each new and full moon)
  function eclipseCheck(t,solar){
    const m=A.moon(t,lat,lon),s=A.sun(t),Rs=A.earthSun(t,m.lam,m.bet,m.distKm).r,
      pim=m.parallax,pis=0.00244/Rs,ss=0.2666/Rs,sm=Math.asin(1737.4/m.distKm)*D,beta=Math.abs(m.bet);
    if(solar){
      const reach=pim-pis+ss+sm;                                          // Moon's shadow touches Earth's disc
      if(beta>reach*0.985)return;
      const ratio=beta/(pim-pis);                                          // below 1 the Moon's shadow axis reaches Earth
      // the Moon's position is good to about 0.1 degree, so eclipses near a boundary are named as such
      let type=ratio<0.95?(Math.abs(sm-ss)<0.004?"total or annular":sm>ss?"total":"annular"):ratio<1.15?"edge":"partial";
      // what it looks like from here: smallest Sun-Moon separation near the new moon
      let best=9,bestT=t,up=false;
      for(let u=t-4*HOUR;u<=t+4*HOUR;u+=120000){
        const mm=A.moon(u,lat,lon),sn=A.sun(u),hs=A.horizon(sn.ra,sn.dec,u,lat,lon),d=sepHor([mm.h,hs]);
        if(d<best){best=d;bestT=u;up=hs.alt>0;}
      }
      const lim=ss+sm;let here;
      if(best<lim){const mag=Math.min(1,(lim-best)/(2*ss));
        here=up?"From here the Sun should be partly covered (roughly "+Math.round(mag*100)+"% of its width) around "+"the time shown; never look at the Sun without proper eclipse glasses."
               :"It happens while the Sun is below your horizon, so it is not visible from here.";}
      else here="It is not expected to be visible from here.";
      const title=type==="edge"?"Partial or annular solar eclipse":type==="total or annular"?"Total or annular solar eclipse":(type==="partial"?"Partial":type==="total"?"Total":"Annular")+" solar eclipse";
      const what=type==="edge"?"The Moon's shadow just grazes the edge of Earth, so this is a partial or annular eclipse over a small area, usually near the poles.":"Visible from part of Earth as "+(type==="annular"||type==="total or annular"?"an ":"a ")+type+" eclipse of the Sun.";
      add(t,title,what+" "+here,"eclipse",{eclipse:true});
    }else{
      const ru=(pim+pis-ss)*1.02,rp=pim+pis+ss;
      if(beta>rp+sm)return;
      const tm=ru-sm-beta,tu=ru+sm-beta;                                    // margins to "total" and to "any umbral shadow"
      const type=tu<-0.12?"penumbral":tu<0.12?"slight":tm>0.15?"total":tm>-0.15?"deep":"partial";
      const faint=type==="penumbral"||type==="slight";
      let up=false,hmax=-90;for(let u=t-2*HOUR;u<=t+2*HOUR;u+=600000){const mm=A.moon(u,lat,lon);hmax=Math.max(hmax,mm.h.alt);if(mm.h.alt>0)up=true;}
      const here=up?"The Moon is above your horizon during the event, so it should be visible from here"+(faint?" (a penumbral eclipse is only a faint darkening and hard to notice).":"."):"The Moon is below your horizon then, so it is not visible from here.";
      const title={total:"Total lunar eclipse",partial:"Partial lunar eclipse",penumbral:"Penumbral lunar eclipse",deep:"Total or nearly total lunar eclipse",slight:"Penumbral or slight partial lunar eclipse"}[type];
      add(t,title,"The Moon passes through "+(faint?"the faint outer part of ":"")+"Earth's shadow. "+here,"eclipse",{eclipse:true});
    }
  }

  // ---- Meteor showers: the night of the peak falls in the window
  const y0=new Date(t0).getUTCFullYear();
  for(const yy of[y0,y0+1])for(const sh of SHOWERS){
    const tp=Date.UTC(yy,sh.m-1,sh.d,12);
    if(tp>=t0-12*HOUR&&tp<=t1){
      const tm=Date.UTC(yy,sh.m-1,sh.d,2-lon/15+0),mo=A.moon(tm,lat,lon),pct=Math.round(mo.frac*100);
      const sky=pct<25?"The Moon is only "+pct+"% lit, so the sky should be dark: a good year.":pct<60?"The Moon is "+pct+"% lit, so some moonlight will wash out the faintest meteors.":"The Moon is "+pct+"% lit and will wash out many meteors.";
      ev.push({t:Math.max(tp,t0),title:sh.n+" meteor shower peaks",detail:"Up to about "+sh.zhr+" meteors an hour under perfect dark skies (fewer in practice). Peak is around "+new Date(Date.UTC(yy,sh.m-1,sh.d)).toLocaleDateString([],{month:"short",day:"numeric",timeZone:"UTC"})+" and varies by a day or so. "+sh.note+" "+sky,kind:"shower",allDay:true});
    }
  }
  ev.sort((a,b)=>a.t-b.t);
  return ev;
}
return {find,SHOWERS};
})(SkyAstro);
if(typeof module!=="undefined")module.exports=SkyEvents;
