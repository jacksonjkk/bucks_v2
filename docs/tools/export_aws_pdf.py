#!/usr/bin/env python3
"""Export the deployment guide. Optional tools: pip install reportlab mistune."""
from pathlib import Path
from html import escape
import hashlib
import re

import mistune
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, PageBreak,
    Preformatted, Table, TableStyle,
)
from reportlab.platypus.tableofcontents import TableOfContents

DOCS = Path(__file__).resolve().parents[1]
SOURCE = DOCS/'AWS_DEPLOYMENT_GUIDE.md'
OUTPUT = DOCS/'AWS_DEPLOYMENT_GUIDE.pdf'
FONT_DIR = Path('/usr/share/fonts/truetype/dejavu')
for name, file in [('Guide', 'DejaVuSans.ttf'), ('Guide-Bold', 'DejaVuSans-Bold.ttf'),
                   ('Guide-Italic', 'DejaVuSans-Oblique.ttf'), ('Code', 'DejaVuSansMono.ttf')]:
    pdfmetrics.registerFont(TTFont(name, str(FONT_DIR/file)))
pdfmetrics.registerFontFamily('Guide', normal='Guide', bold='Guide-Bold', italic='Guide-Italic', boldItalic='Guide-Bold')

NAVY = colors.HexColor('#14283E')
GREEN = colors.HexColor('#207461')
BODY = colors.HexColor('#26364A')
GRAY = colors.HexColor('#617184')
LIGHT = colors.HexColor('#F1F5F9')
WIDTH, HEIGHT = A4
MARGIN = 46
CONTENT = WIDTH-2*MARGIN
styles = {
    'body': ParagraphStyle('Body', fontName='Guide', fontSize=9.4, leading=14.2,
                           textColor=BODY, spaceAfter=8, splitLongWords=True),
    'section': ParagraphStyle('SectionHeading', fontName='Guide-Bold', fontSize=15,
                              leading=20, textColor=NAVY, spaceBefore=20, spaceAfter=10,
                              keepWithNext=True),
    'subsection': ParagraphStyle('Subsection', fontName='Guide-Bold', fontSize=11,
                                 leading=16, textColor=GREEN, spaceBefore=12,
                                 spaceAfter=7, keepWithNext=True),
    'cell': ParagraphStyle('Cell', fontName='Guide', fontSize=8, leading=12,
                           textColor=BODY, splitLongWords=True),
    'headcell': ParagraphStyle('HeadCell', fontName='Guide-Bold', fontSize=8,
                               leading=12, textColor=colors.white),
    'code': ParagraphStyle('CodeBlock', fontName='Code', fontSize=7.35, leading=10.8,
                           textColor=NAVY, backColor=LIGHT, borderColor=colors.HexColor('#D9E3EC'),
                           borderWidth=.5, borderPadding=8, spaceBefore=4, spaceAfter=13),
}


def inline(tokens):
    out = []
    for token in tokens:
        kind = token['type']
        value = escape(token.get('raw', ''))
        child = inline(token.get('children', []))
        if kind == 'text': out.append(value)
        elif kind == 'codespan': out.append('<font name="Code" size="8">'+value+'</font>')
        elif kind == 'strong': out.append('<b>'+child+'</b>')
        elif kind == 'emphasis': out.append('<i>'+child+'</i>')
        elif kind == 'link': out.append('<a color="#207461" href="'+escape(token['attrs']['url'], quote=True)+'">'+child+'</a>')
        elif kind == 'linebreak': out.append('<br/>')
        elif kind == 'softbreak': out.append(' ')
        else: out.append(child or value)
    return ''.join(out)


def code_text(raw, bash):
    """Wrap long shell commands at unquoted spaces, using real continuations."""
    output = []
    for line in raw.rstrip('\n').splitlines():
        while bash and len(line) > 103:
            quote, escaped, breaks = None, False, []
            for i, char in enumerate(line):
                if escaped: escaped = False; continue
                if char == '\\' and quote != "'": escaped = True; continue
                if quote:
                    if char == quote: quote = None
                elif char in ('"', "'"): quote = char
                elif char == ' ' and i > 8: breaks.append(i)
            choices = [i for i in breaks if i <= 99]
            if not choices: break
            index = choices[-1]
            output.append(line[:index]+' \\')
            line = '    '+line[index+1:]
        output.append(line)
    return '\n'.join(output)


def flow(tokens):
    items = []
    for token in tokens:
        kind = token['type']
        if kind == 'heading':
            level = token['attrs']['level']
            if level == 1: continue
            items.append(Paragraph(inline(token['children']), styles['section' if level == 2 else 'subsection']))
        elif kind in ('paragraph', 'block_text'):
            items.append(Paragraph(inline(token['children']), styles['body']))
        elif kind == 'block_code':
            info = token.get('attrs', {}).get('info', '')
            text = code_text(token['raw'], info == 'bash')
            max_width = max((pdfmetrics.stringWidth(line, 'Code', 7.35) for line in text.splitlines()), default=0)
            size = min(7.35, 7.35*(CONTENT-20)/max_width) if max_width else 7.35
            style = ParagraphStyle('FittedCode', parent=styles['code'], fontSize=size, leading=max(9, size*1.45))
            items.append(Preformatted(text, style))
        elif kind == 'list':
            ordered = token.get('attrs', {}).get('ordered', False)
            for index, item in enumerate(token['children'], 1):
                first = True
                for child in item['children']:
                    if child['type'] in ('paragraph', 'block_text'):
                        style = ParagraphStyle('ListBody', parent=styles['body'], leftIndent=15,
                                               firstLineIndent=0, bulletIndent=0, spaceAfter=5)
                        bullet = str(index)+'.' if ordered else '•'
                        items.append(Paragraph(inline(child['children']), style, bulletText=bullet if first else None))
                        first = False
                    else: items.extend(flow([child]))
            items.append(Spacer(1, 4))
        elif kind == 'table':
            head = token['children'][0]['children']
            body = token['children'][1]['children']
            rows = [[Paragraph(inline(cell['children']), styles['headcell']) for cell in head]]
            rows.extend([[Paragraph(inline(cell['children']), styles['cell']) for cell in row['children']] for row in body])
            count = len(head)
            widths = [CONTENT*.35, CONTENT*.65] if count == 2 else [CONTENT/count]*count
            table = Table(rows, colWidths=widths, repeatRows=1, hAlign='LEFT')
            table.setStyle(TableStyle([
                ('BACKGROUND', (0,0), (-1,0), NAVY), ('VALIGN', (0,0), (-1,-1), 'TOP'),
                ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, LIGHT]),
                ('LEFTPADDING', (0,0), (-1,-1), 8), ('RIGHTPADDING', (0,0), (-1,-1), 8),
                ('TOPPADDING', (0,0), (-1,-1), 7), ('BOTTOMPADDING', (0,0), (-1,-1), 7),
                ('LINEBELOW', (0,-1), (-1,-1), .5, colors.HexColor('#D9E3EC')),
            ]))
            items.extend([Spacer(1,4), table, Spacer(1,12)])
        elif kind == 'block_quote': items.extend(flow(token['children']))
    return items


def page(canvas, doc):
    canvas.saveState()
    if doc.page > 1:
        canvas.setFont('Guide-Bold', 7.4); canvas.setFillColor(GRAY)
        canvas.drawString(MARGIN, HEIGHT-26, 'SERIALTRADERS  /  BUCKSHOTS')
        canvas.setFont('Guide', 7.4); canvas.drawRightString(WIDTH-MARGIN, HEIGHT-26, 'AWS deployment guide')
        canvas.setStrokeColor(colors.HexColor('#D9E3EC'))
        canvas.line(MARGIN, HEIGHT-33, WIDTH-MARGIN, HEIGHT-33)
    canvas.setFillColor(GRAY); canvas.setFont('Guide', 7.4)
    canvas.drawString(MARGIN, 25, 'Deployment recorded: 11 November 2026')
    canvas.drawRightString(WIDTH-MARGIN, 25, str(doc.page))
    canvas.restoreState()


class GuideDoc(BaseDocTemplate):
    def afterFlowable(self, item):
        if isinstance(item, Paragraph) and item.style.name == 'SectionHeading':
            text = item.getPlainText()
            key = 'section-'+hashlib.sha1(text.encode()).hexdigest()[:12]
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(text, key, 0)
            self.notify('TOCEntry', (0, escape(text), self.page, key))


def main():
    document = GuideDoc(str(OUTPUT), pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN,
                        topMargin=48, bottomMargin=45, title='SerialTraders Buckshots — Complete AWS Deployment Guide',
                        author='SerialTraders Buckshots', subject='EC2, Docker, DuckDNS, HTTPS, admin access and Android setup')
    document.addPageTemplates(PageTemplate(id='guide', frames=[Frame(MARGIN,45,CONTENT,HEIGHT-93,
                                      leftPadding=0,rightPadding=0,topPadding=0,bottomPadding=0)], onPage=page))
    cover_label = ParagraphStyle('CoverLabel', fontName='Guide-Bold', fontSize=11, leading=16, textColor=GREEN, spaceAfter=20)
    cover_title = ParagraphStyle('CoverTitle', fontName='Guide-Bold', fontSize=34, leading=42, textColor=NAVY, spaceAfter=20)
    cover_body = ParagraphStyle('CoverBody', parent=styles['body'], fontSize=12, leading=19)
    story = [Spacer(1,70), Paragraph('SERIALTRADERS  /  BUCKSHOTS',cover_label),
             Paragraph('Your complete<br/>AWS deployment<br/>guide',cover_title),
             Paragraph('From launching EC2 to a working HTTPS backend<br/>and Android signal app connection.',cover_body),
             Spacer(1,28)]
    for title, value in [('PUBLIC ADDRESS','https://serialbucks.duckdns.org'),
                          ('SERVER','Ubuntu 26.04 LTS · EC2 t2.small · us-east-1'),
                          ('DEPLOYMENT RECORD','11 November 2026')]:
        story.extend([Paragraph(title, cover_label), Paragraph(escape(value),cover_body),Spacer(1,14)])
    story.extend([Spacer(1,22),Paragraph('Includes the commands used, verified results, troubleshooting, updates and backup procedures.', styles['body']),PageBreak()])
    story.append(Paragraph('Contents',cover_title))
    toc = TableOfContents()
    toc.levelStyles = [ParagraphStyle('TOC', fontName='Guide', fontSize=9.1, leading=16.5,
                                      leftIndent=0, firstLineIndent=0, textColor=BODY, spaceBefore=4)]
    toc.dotsMinLevel = 0
    story.extend([toc,PageBreak()])
    markdown = mistune.create_markdown(renderer='ast', plugins=['table'])
    story.extend(flow(markdown(SOURCE.read_text())))
    document.multiBuild(story)
    print(OUTPUT)


if __name__ == '__main__':
    main()
