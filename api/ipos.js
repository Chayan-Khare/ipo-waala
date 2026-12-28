// IPO WAALA live data API — har 15 minute fresh data, GitHub schedule par nirbhar nahi.
// Static data/ipos.json ko base rakhkar iposaathi se live GMP/subscription/status merge karta hai.
const MONTHS = {Jan:1,Feb:2,Mar:3,Apr:4,May:5,Jun:6,Jul:7,Aug:8,Sep:9,Oct:10,Nov:11,Dec:12};
const HEADERS = {"User-Agent":"Mozilla/5.0 (compatible; IPOWAALA-bot/1.0; +https://ipo-waala.vercel.app)"};

function stripHtml(html){
  return html.replace(/<style[\s\S]*?<\/style>/gi," ")
    .replace(/<[^>]+>/g," ")
    .replace(/&amp;/g,"&").replace(/&#8377;/g,"₹")
    .replace(/\s+/g," ");
}
function parseDate(s){
  const m = s.trim().match(/(\d{1,2}) ([A-Z][a-z]{2}) (\d{4})/);
  if(!m) return null;
  return `${m[3]}-${String(MONTHS[m[2]]).padStart(2,"0")}-${String(+m[1]).padStart(2,"0")}`;
}
function nameKey(name){
  return (name.toLowerCase().match(/[a-z]+/g)||[])
    .filter(w=>!["limited","ltd","india","the","ipo"].includes(w))
    .slice(0,2).join(" ");
}
const ROW_RE = /([A-Z][A-Za-z0-9&().\- ]+?) IPO ₹([\d,]+)(?:\s*–\s*₹([\d,]+))? (?:(\d+(?:\.\d+)?)x|N\/A) (?:₹(-?\d+(?:\.\d+)?) \((-?\d+(?:\.\d+)?)%\)|N\/A)(?: N\/A)? (\d{1,2} [A-Z][a-z]{2} \d{4}) (\d{1,2} [A-Z][a-z]{2} \d{4})/g;

function parsePrimary(raw){
  const text = stripHtml(raw);
  const slugs = {};
  for(const m of raw.matchAll(/href="(\/ipo\/[^"]+\/)"[^>]*>([^<]+) IPO</g)){
    slugs[nameKey(m[2])] = m[1];
  }
  const smeAt = text.indexOf("SME IPO GMP Open now");
  const halves = [
    [smeAt>0 ? text.slice(0,smeAt) : text, "Mainboard"],
    [smeAt>0 ? text.slice(smeAt) : "", "SME"]
  ];
  const headings = [["Open now","live"],["Upcoming","upcoming"],
                    ["Closed, waiting to list","closed"],["Recently listed","listed"]];
  const rows = [];
  for(const [half,type] of halves){
    if(!half) continue;
    const marks = [];
    for(const [head,status] of headings){
      let idx = half.indexOf(head);
      while(idx>=0){ marks.push([idx,status]); idx = half.indexOf(head, idx+1); }
    }
    marks.sort((a,b)=>a[0]-b[0]);
    marks.forEach(([pos,status],i)=>{
      const seg = half.slice(pos, i+1<marks.length ? marks[i+1][0] : half.length);
      for(const m of seg.matchAll(ROW_RE)){
        let name = m[1].trim().replace(/^.*?(?:Opens Closes|Closes) /,"");
        const low = +m[2].replace(/,/g,"");
        rows.push({
          name, type, status,
          price_low: low,
          price_high: m[3] ? +m[3].replace(/,/g,"") : low,
          sub_total: m[4]!=null ? +m[4] : null,
          gmp: m[5]!=null ? +m[5] : null,
          open: parseDate(m[7]), close: parseDate(m[8]),
          slug: slugs[nameKey(name)] || null
        });
      }
    });
  }
  const seen = new Set(), out = [];
  for(const r of rows){
    const k = nameKey(r.name);
    if(seen.has(k)) continue;
    seen.add(k); out.push(r);
  }
  return out;
}

async function parseDetail(slug){
  const out = {};
  try{
    const res = await fetch("https://iposaathi.com"+slug, {headers:HEADERS});
    if(!res.ok) return out;
    const text = stripHtml(await res.text());
    let m;
    if(m = text.match(/Lot Size ([\d,]+) shares/)) out.lot = +m[1].replace(/,/g,"");
    if(m = text.match(/Issue Size ₹([\d,]+(?:\.\d+)?) Cr/)) out.issue_cr = Math.round(+m[1].replace(/,/g,""));
    if(m = text.match(/Listing (\d{1,2} [A-Z][a-z]{2} \d{4})/)) out.listing = parseDate(m[1]);
    for(const [label,field] of [["QIB","sub_qib"],["NII","sub_nii"],["Retail","sub_retail"]]){
      const mm = text.match(new RegExp(`\\b${label} [\\d,]+(?:\\.\\d+)? [\\d,]+(?:\\.\\d+)? (\\d+(?:\\.\\d+)?)x`));
      if(mm) out[field] = +mm[1];
    }
    if(m = text.match(/listed on \d{1,2} [A-Z][a-z]{2} \d{4} at ₹([\d,]+(?:\.\d+)?) \(([+-]?\d+(?:\.\d+)?)%/)){
      out.listing_price = +m[1].replace(/,/g,"");
      out.actual_gain_pct = +m[2];
    }
    if(m = text.match(/About [A-Z].*? Limited is (.+?) Summarised from/)) out.about = m[1].trim().slice(0,600);
  }catch(e){ /* detail fail = purana data chalega */ }
  return out;
}


// Dusra GMP source (ipoinfo) — iposaathi ka GMP aksar purana reh jata hai.
async function fetchGmpInfo(){
  const map={};
  try{
    const r=await fetch("https://www.ipoinfo.ai/ipo-gmp",{headers:HEADERS});
    if(!r.ok) return map;
    const text=stripHtml(await r.text());
    const re=/([A-Z][A-Za-z&]+(?: [A-Z][A-Za-z&]+){0,4}) IPO (?:Open|Upcoming|Closed|Listed) \+?₹(-?\d+(?:\.\d+)?) \(/g;
    for(const m of text.matchAll(re)){
      map[nameKey(m[1].trim())]=+m[2];
    }
  }catch(e){}
  return map;
}


// Sabse fresh source (alphave): GMP + total subscription, minute-level updates.
async function fetchAlphave(){
  const map={};
  try{
    const r=await fetch("https://www.alphave.in/ipo",{headers:HEADERS});
    if(!r.ok) return map;
    let text=await r.text();
    text=text.replace(/<style[\s\S]*?<\/style>/gi," ").replace(/<script[\s\S]*?<\/script>/gi," ");
    text=stripHtml(text);
    const re=/₹(-?\d+(?:\.\d+)?) \+ ?(-?\d+(?:\.\d+)?) % ([\d.]+) ×/g;
    for(const m of text.matchAll(re)){
      const before=text.slice(Math.max(0,m.index-260),m.index);
      const names=[...before.matchAll(/([A-Z][A-Za-z&().\-]+(?: [A-Z][A-Za-z&().\-]+){0,4})(?: Limited)? (?:Mainboard|SME) /g)];
      if(!names.length) continue;
      const name=names[names.length-1][1].replace(/^(Subscription|GMP) /,"");
      map[nameKey(name)]={gmp:+m[1],sub_total:+m[3]};
    }
  }catch(e){}
  return map;
}


// IPO Ji: BSE+NSE live category subscription (sabse accurate).
async function fetchIpoJi(){
  const map={};
  try{
    const r=await fetch("https://www.ipoji.com/ipo-subscription-status-live-bidding-data-bse-nse",{headers:HEADERS});
    if(!r.ok) return map;
    const text=stripHtml(await r.text());
    const re=/([A-Z][A-Za-z&().\- ]+?) IPO Subscription Status Live (?:Mainboard|BSE SME|NSE SME) QIB ([\d.]+|—)x? NII ([\d.]+)x (?:Retail|Individual) ([\d.]+)x Total ([\d.]+)x/g;
    for(const m of text.matchAll(re)){
      map[nameKey(m[1].trim().replace(/^(PM|AM) /,""))]={
        sub_qib:m[2]==="—"?null:+m[2], sub_nii:+m[3], sub_retail:+m[4], sub_total:+m[5]
      };
    }
    // SME rows overview table se (QIB dash wala format)
    const re2=/([A-Z][A-Za-z&().\- ]+?) Live IPO subscription status (?:BSE SME|NSE SME) [A-Z][a-z]{2} \d{1,2}, \d{4} — ([\d.]+)x ([\d.]+)x ([\d.]+)x/g;
    for(const m of text.matchAll(re2)){
      map[nameKey(m[1].trim())]={sub_qib:null,sub_nii:+m[2],sub_retail:+m[3],sub_total:+m[4]};
    }

    const re3=/([A-Z][A-Za-z&().\- ]+?) IPO Subscription Status Live (?:BSE SME|NSE SME) NII ([\d.]+)x Individual ([\d.]+)x Total ([\d.]+)x/g;
    for(const m of text.matchAll(re3)){
      map[nameKey(m[1].trim().replace(/^(PM|AM) /,""))]={sub_qib:null,sub_nii:+m[2],sub_retail:+m[3],sub_total:+m[4]};
    }
  }catch(e){}
  return map;
}

module.exports = async (req, res) => {
  const host = req.headers.host;
  let base;
  try{
    const r = await fetch(`https://${host}/data/ipos.json`);
    base = await r.json();
  }catch(e){
    res.status(500).json({error:"base data load fail"});
    return;
  }
  const ipos = base.ipos || [];
  const byKey = {};
  ipos.forEach(i => byKey[nameKey(i.name)] = i);
  try{
    const r = await fetch("https://iposaathi.com/gmp/", {headers:HEADERS});
    if(r.ok){
      const rows = parsePrimary(await r.text());
      const detailJobs = [];
      for(const row of rows){
        const key = nameKey(row.name);
        let ipo = byKey[key];
        const isNew = !ipo;
        if(isNew){
          ipo = {name:row.name,type:row.type,status:row.status,sector:"",note:"",
                 lot:null,issue_cr:null,listing:null,sub_qib:null,sub_nii:null,
                 sub_retail:null,sub_total:null,gmp:null};
          ipos.push(ipo); byKey[key] = ipo;
        }
        const wasListed = !isNew && ipo.status === "listed";
        ipo.type = row.type; ipo.status = row.status;
        ipo.price_low = row.price_low; ipo.price_high = row.price_high;
        ipo.open = row.open; ipo.close = row.close;
        if(!wasListed){
          if(row.gmp != null) ipo.gmp = row.gmp;
          if(row.sub_total != null) ipo.sub_total = row.sub_total;
        }
        const needDetail = isNew || ["live","upcoming","closed"].includes(row.status)
                           || ipo.actual_gain_pct == null;
        if(needDetail && row.slug){
          detailJobs.push(parseDetail(row.slug).then(detail=>{
            for(const f of ["lot","issue_cr","listing","about","sub_qib","sub_nii",
                            "sub_retail","listing_price","actual_gain_pct"]){
              if(f.startsWith("sub_") && row.status === "upcoming") continue;
              if(detail[f] != null) ipo[f] = detail[f];
            }
          }));
        }
      }
      await Promise.all(detailJobs);
      const [gmpInfo,alphave,ipoji]=await Promise.all([fetchGmpInfo(),fetchAlphave(),fetchIpoJi()]);
      for(const ipo of ipos){
        if(ipo.status==="listed") continue;
        const g=gmpInfo[nameKey(ipo.name)];
        if(g!=null) ipo.gmp=g;
        const av=alphave[nameKey(ipo.name)];
        if(av){ ipo.gmp=av.gmp; ipo.sub_total=av.sub_total; }
        const ij=ipoji[nameKey(ipo.name)];
        if(ij && (ipo.status==="live" || ipo.status==="upcoming")){
          ipo.sub_total=ij.sub_total;
          if(ij.sub_qib!=null) ipo.sub_qib=ij.sub_qib;
          ipo.sub_nii=ij.sub_nii; ipo.sub_retail=ij.sub_retail;
        }
      }

      // Date-based status correction (IST): source heading late ho toh bhi
      // open date aate hi IPO khud LIVE ho jayega.
      const todayIST=new Date().toLocaleDateString("en-CA",{timeZone:"Asia/Kolkata"});
      for(const ipo of ipos){
        if(ipo.status==="listed") continue;
        if(ipo.open && ipo.close && ipo.open<=todayIST && todayIST<=ipo.close) ipo.status="live";
        else if(ipo.close && ipo.close<todayIST) ipo.status="closed";
        else if(ipo.open && ipo.open>todayIST) ipo.status="upcoming";
      }
      const order = {live:0,upcoming:1,closed:2,listed:3};
      ipos.sort((a,b)=>{
        const byStatus = (order[a.status]??9)-(order[b.status]??9);
        if(byStatus) return byStatus;
        // Listed mein sabse recent listing sabse upar.
        if(a.status === "listed")
          return String(b.listing||"").localeCompare(String(a.listing||""));
        return String(a.close||"").localeCompare(String(b.close||""));
      });
      base.updated_at = new Date().toISOString();
    }
  }catch(e){ /* live source fail = static data hi sahi */ }
  res.setHeader("Content-Type","application/json; charset=utf-8");
  // CDN cache 1 minute: subscription minute-level fresh rehta hai.
  res.setHeader("Cache-Control","public, s-maxage=60, stale-while-revalidate=120");
  res.status(200).json(base);
};
