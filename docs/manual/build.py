"""Build bilingual operator documentation from reviewed Markdown and source records.

Run: python3 docs/manual/build.py [--pdf]
Text generation requires Pandoc; PDF generation additionally uses Node and Chrome.
No scientific data or external services are accessed during a build.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
from pathlib import Path
import re
import subprocess

RENDERER = Path(__file__).resolve().parent
ROOT = RENDERER
REPOSITORY = RENDERER.parent.parent
LANGUAGES = ('en', 'de')
HEADING = re.compile(r'^## (.+) \{#([a-z0-9-]+)\}\s*$', re.M)
CITATION = re.compile(r'\[([DLSP]\d{2})\]')
LABELS = {
 'en': {'contents':'Contents','sources':'Source records','provider':'Provider / author','role':'Role in application','evidence':'Implementation / provenance evidence','links':'Provider / literature links','local':'Local project evidence; no public provider URL established.','revision':'Documentation snapshot','groups':{'data':'Datasets','literature':'Method literature','software':'Software and interface references','project':'Project provenance'},'status':{'used':'Used','acquisition':'Acquisition only','adapter':'Adapter capability','historical':'Historical replay','display':'Display only','context':'Context','method':'Method reference','reference':'Design/reference','provenance':'Provenance'}},
 'de': {'contents':'Inhaltsverzeichnis','sources':'Quelleneinträge','provider':'Anbieter / Autor','role':'Rolle in der Anwendung','evidence':'Implementierungs- / Herkunftsbelege','links':'Anbieter- / Literaturverweise','local':'Lokaler Projektbeleg; keine öffentliche Anbieter-URL festgestellt.','revision':'Dokumentationsstand','groups':{'data':'Datensätze','literature':'Methodenliteratur','software':'Software- und Schnittstellenreferenzen','project':'Projektherkunft'},'status':{'used':'Genutzt','acquisition':'Nur Beschaffung','adapter':'Adapterangebot','historical':'Historische Wiedergabe','display':'Nur Darstellung','context':'Kontext','method':'Methodenreferenz','reference':'Entwurfsreferenz','provenance':'Herkunft'}}}

def read_json(path):
 return json.loads(path.read_text(encoding='utf-8'))

def chapters(language, structure, identifiers):
 source = (ROOT / f'manual.{language}.md').read_text(encoding='utf-8')
 matches = list(HEADING.finditer(source))
 result = []
 for index, match in enumerate(matches):
  body = source[match.end():matches[index+1].start() if index+1<len(matches) else len(source)].strip()
  unknown = set(CITATION.findall(body))-identifiers
  if unknown:
   raise ValueError(f'{language}: unknown source references: {unknown}')
  result.append({'id':match[2],'title':match[1],'body':body})
 if [item['id'] for item in result] != [item['id'] for item in structure['chapters']]:
  raise ValueError(f'{language}: chapter IDs/order differ from structure.json')
 for item, definition in zip(result, structure['chapters']):item['group']=definition['group']
 return result

def bibliography(sources, language):
 labels=LABELS[language]; blocks=[]
 for kind, title in labels['groups'].items():
  blocks.append(f'### {title}\n')
  for item in sources:
   if item['kind']!=kind:continue
   blocks.append(f"#### [{item['id']}] {item['title'][language]} {{#source-{item['id']}}}\n")
   blocks.append(f"**{labels['provider']}:** {item['provider']}  \n**{labels['role']}:** {labels['status'][item['status']]}\n\n{item['use'][language]}\n")
   blocks.append(f"**{labels['evidence']}:** "+'; '.join(f'`{path}`' for path in item['evidence'])+'\n')
   blocks.append(f"**{labels['links']}:**\n\n"+'\n'.join(f'- <{url}>' for url in item['urls'])+'\n' if item['urls'] else labels['local']+'\n')
 return '\n'.join(blocks)

def diagram(language):
 text=(ROOT.parent/'figures/green_ampt_workflow.svg').read_text(encoding='utf-8')
 if language=='de':
  translations={
   'Burgwald spatial Green-Ampt workflow':'Räumliches Green-Ampt in Burgwald',
   'From mapped inputs to effective rain and the parameter preview':'Von kartierten Eingaben zum wirksamen Regen und zur Parametervorschau',
   'HLNUG BFD50 soil groups':'HLNUG-BFD50-Bodengruppen','Project text-to-texture proxy':'Projektzuordnung Text → Textur',
   'BFD50 field capacity to 1 m':'BFD50-Feldkapazität bis 1 m','STUFE → initial moisture lookup':'STUFE → Anfangsfeuchteannahme','An assumption, not current moisture':'Annahme, keine aktuelle Feuchte',
   'CORINE Land Cover 2018':'CORINE Land Cover 2018','100 m source → nearest case class':'100-m-Quelle → nächste Fallklasse','Project class-to-sealing lookup':'Projektzuordnung Klasse → Versiegelung',
   'K_s: saturated conductivity':'K_s: gesättigte Leitfähigkeit','mm/h · texture lookup':'mm/h · Texturzuordnung',
   'A = ψ Δθ: suction × deficit':'A = ψ Δθ: Saughöhe × Defizit','mm · suction and assumed moisture':'mm · Saughöhe und Feuchteannahme',
   'p: impervious fraction':'p: Versiegelungsanteil','Stored 0–1 · displayed 0–100%':'Gespeichert 0–1 · angezeigt 0–100 %',
   'All three rasters share the prepared 10 m case grid (EPSG:25832).':'Alle drei Raster nutzen das vorbereitete 10-m-Fallraster (EPSG:25832).',
   'Five-minute rain P':'Fünf-Minuten-Regen P','Radar / stations / adapter':'Radar / Stationen / Adapter','Depth mm → rate 12 P mm/h':'Höhe mm → Rate 12 P mm/h',
   'Analysis: Green-Ampt losses':'Analyse: Green-Ampt-Verluste','Cell rainfall + K_s, A, p + state F':'Zellregen + K_s, A, p + Zustand F',
   'Itzï: surface-water routing':'Itzï: Oberflächenwasserfluss','Effective rain, terrain, roughness':'Wirksamer Regen, Gelände, Rauheit','Zero additional infiltration loss':'Kein weiterer Infiltrationsabzug',
   'Rainfall infiltration loss':'Infiltrationsverlust des Regens','(1 − p) I · recorded in m³':'(1 − p) I · protokolliert in m³',
   'Simulated depth and outflow':'Simulierte Tiefe und Abfluss','Numerical budget ≠ field validation':'Numerische Bilanz ≠ Feldvalidierung',
   'Saved display branch':'Gespeicherte Darstellung',
   'Saved forcing-product parameters':'Gespeicherte Antriebsparameter','Three rasters + layers.json metadata':'Drei Raster + layers.json-Metadaten',
   'Setup maps and source table':'Karten und Quellen in Schritt 3','Reads saved data; starts no model':'Liest gespeicherte Daten; kein Modellstart',
   "Event run: F starts at the selected window. Prepared forecast: retain the full product's preceding infiltration history.":'Ereignislauf: F beginnt im gewählten Fenster. Vorbereitete Prognose: vorangehende Infiltration des Gesamtprodukts bleibt erhalten.',
   'Schematic of the Burgwald implementation · Blue: calculation inputs · Orange dashed: saved product preview · 11 Dec 2026':'Schema der Burgwald-Implementierung · Blau: Recheneingaben · Orange gestrichelt: Produktvorschau · 11. Dez. 2026'}
  for original, translated in translations.items():text=text.replace(original,translated)
 encoded=base64.b64encode(text.encode()).decode()
 label='Green-Ampt workflow' if language=='en' else 'Green-Ampt-Ablauf'
 return f'<figure><img alt="{label}" src="data:image/svg+xml;base64,{encoded}"></figure>'

def render(markdown):
 return subprocess.run(['pandoc','--from=markdown+pipe_tables+header_attributes','--to=html5','--wrap=none'],input=markdown,text=True,capture_output=True,check=True).stdout

def build(pdf=False):
 structure=read_json(ROOT/'structure.json'); catalog=read_json(ROOT/'sources.json');sources=catalog['sources']
 ids=[s['id'] for s in sources]
 if len(ids)!=len(set(ids)):raise ValueError('Duplicate source IDs')
 for source in sources:
  for language in LANGUAGES:
   if not source['title'].get(language) or not source['use'].get(language):raise ValueError('Incomplete source translation')
  for path in source['evidence']:
   if not path.startswith('external:') and not (REPOSITORY/path).exists():raise ValueError(f'Missing evidence path: {path}')
 fingerprint=hashlib.sha256()
 for path in [ROOT/'structure.json',ROOT/'sources.json',ROOT/'manual.en.md',ROOT/'manual.de.md',RENDERER/'print.css',RENDERER/'print_pdf.mjs',RENDERER/'build.py',ROOT.parent/'figures/green_ampt_workflow.svg']:
  fingerprint.update(path.name.encode());fingerprint.update(path.read_bytes())
 revision=fingerprint.hexdigest()[:16]
 output=(ROOT/structure.get('output_directory','output')).resolve();output.mkdir(parents=True,exist_ok=True)
 for language in LANGUAGES:
  sections=chapters(language,structure,set(ids));labels=LABELS[language]
  sections[-1]['body']+='\n\n'+bibliography(sources,language)
  for index, section in enumerate(sections,1):
   section['body']=section['body'].replace('{{source-count}}',str(len(sources)))
   body=CITATION.sub(lambda m:f'[{m[0]}](#source-{m[1]})' if not m.start() or section['body'][m.start()-1]!='#' else m[0],section['body'])
   # Source headings keep their literal identifiers; link only bracket references in prose.
   body=re.sub(r'^(#### )\[\[([DLSP]\d{2})\]\]\(#source-\2\)',r'\1[\2]',body,flags=re.M)
   body=body.replace('{{green-ampt-diagram}}',diagram(language))
   section['html']=render(body)
   section['number']=index
   del section['body']
  document={'schema_version':1,'language':language,'date':structure['review_date'],'revision':revision,'title':structure['title'][language],'subtitle':structure['subtitle'][language],'brand':structure.get('brand',{}).get(language,'HyMoSim'),'groups':[{'id':g['id'],'title':g['title'][language]} for g in structure['groups']],'chapters':sections,'source_count':len(sources),'pdf':f'/manual/{language}.pdf'}
  (output/f'manual.{language}.json').write_text(json.dumps(document,ensure_ascii=False,indent=2)+'\n')
  toc=''.join(f'<li><a href="#{s["id"]}">{s["number"]}. {html.escape(s["title"])}</a></li>' for s in sections)
  article=''.join(f'<section class="chapter" id="{s["id"]}"><h2>{s["number"]}. {html.escape(s["title"])}</h2>{s["html"]}</section>' for s in sections)
  style=(RENDERER/'print.css').read_text()
  title=html.escape(document['title']);subtitle=html.escape(document['subtitle'])
  brand=html.escape(structure.get('brand',{}).get(language,'HyMoSim'))
  page=f'<!doctype html><html lang="{language}"><head><meta charset="utf-8"><title>{title}</title><style>{style}</style></head><body><header class="cover"><div class="brand">{brand}</div><h1>{title}</h1><p class="subtitle">{subtitle}</p><p>{labels["revision"]}: {document["date"]}<br>{len(sections)} {"chapters" if language=="en" else "Kapitel"} · {len(sources)} {labels["sources"]}<br>EN / DE · {revision}</p></header><nav class="contents"><h2>{labels["contents"]}</h2><ol>{toc}</ol></nav><main>{article}</main></body></html>'
  (output/f'manual.{language}.html').write_text(page)
 if pdf:
  subprocess.run(['node',str(RENDERER/'print_pdf.mjs'),str(output)],check=True)
 elif (output/'manifest.json').exists() and read_json(output/'manifest.json').get('revision')!=revision:
  # Never advertise a previous PDF as the current translated content revision.
  for language in LANGUAGES:
   (output/f'burgwaldhydro-manual.{language}.pdf').unlink(missing_ok=True)
 files=[]
 for path in sorted(output.iterdir()):
  if path.name=='manifest.json' or not path.is_file():continue
  files.append({'path':path.name,'bytes':path.stat().st_size,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
 (output/'manifest.json').write_text(json.dumps({'schema_version':1,'review_date':structure['review_date'],'revision':revision,'languages':list(LANGUAGES),'chapters':len(structure['chapters']),'sources':len(sources),'files':files},indent=2)+'\n')
 print(f'Built EN/DE: {len(structure["chapters"])} chapters, {len(sources)} sources, revision {revision}')

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('--pdf',action='store_true')
 parser.add_argument('--source-dir',type=Path,required=True,help='Application-owned manual source directory')
 args=parser.parse_args();ROOT=args.source_dir.resolve();build(args.pdf)
