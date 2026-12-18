"""Build the PDF CVs from resume.json.

    python convert_resume_pdf.py            # both: ../pdf/my_resume.pdf and ../pdf/my_resume_cn.pdf
    python convert_resume_pdf.py --lang en  # English only (pdflatex)
    python convert_resume_pdf.py --lang cn  # Chinese only (xelatex + ctex)

The Chinese CV takes every fact from resume.json and its wording from resume_cn.json, a table
from each English string to its Chinese text. Publication titles, authors and venues stay in
English. When resume.json gains a string that resume_cn.json does not translate, the Chinese
build stops and lists it.
"""
import json
import subprocess
import sys
import os
import re
from collections import Counter

MUSIC_URL = 'https://albertgary.github.io/music/'

LABELS = {
    'en': {
        'education': 'EDUCATION', 'work': 'WORK EXPERIENCE', 'publications': 'PUBLICATIONS',
        'hobbies_skills': r'HOBBIES \& SKILLS',
        'core_fields': 'Core Fields', 'thesis': 'Thesis Title', 'result': 'Graduate Result',
        'dissertation': 'Dissertation Title', 'mentor': 'Mentor', 'supervisor': 'Supervisor',
        'supervisors': 'Supervisors', 'colon': ': ', 'now': 'Now',
        'scholar': 'Google Scholar', 'github': 'GitHub', 'website': 'Personal Website',
        'hobbies': 'Hobbies', 'languages': 'Languages',
        'hobbies_text': f"I make Hiphop Music in my spare time, two \\href{{{MUSIC_URL}}}{{mixtapes}} released.",
    },
    'cn': {
        'education': '教育背景', 'work': '工作经历', 'publications': '学术论文',
        'hobbies_skills': '兴趣与技能',
        'core_fields': '研究方向', 'thesis': '博士论文', 'result': '毕业成绩',
        'dissertation': '毕业论文', 'mentor': '导师', 'supervisor': '导师',
        'supervisors': '导师', 'colon': '：', 'now': '至今',
        'scholar': '谷歌学术', 'github': 'GitHub', 'website': '个人主页',
        'hobbies': '爱好', 'languages': '语言',
        'hobbies_text': f"业余时间创作嘻哈音乐，已发行两张\\href{{{MUSIC_URL}}}{{混音带}}。",
    },
}

# Chinese CV body type size and line spacing in pt (the English CV keeps 10pt on 12pt)
# 9 on 12.25 is the largest that keeps the Chinese CV on one page with airy lines
CN_FONT = ('9', '12.25')

# English academic titles and their Chinese form, which follows the name
TITLES_CN = [('Assoc. Prof. ', '副教授'), ('Prof. ', '教授'), ('Dr. ', '博士')]

def escape_latex(text):
    """Escape special LaTeX characters"""
    if not text:
        return ""
    replacements = {
        '&': r'\&',
        '%': r'\%',
        '$': r'\$',
        '#': r'\#',
        '_': r'\_',
        '{': r'\{',
        '}': r'\}',
        '~': r'\textasciitilde{}',
        '^': r'\^{}',
    }
    for old, new in replacements.items():
        text = text.replace(old, new)
    return text

def format_date(date_str, lang='en'):
    """'2024-01-01' -> 'Jan. 2024' (en) or '2024.01' (cn)"""
    if not date_str or date_str == "Now":
        return LABELS[lang]['now']
    try:
        from datetime import datetime
        date_obj = datetime.fromisoformat(date_str)
        if lang == 'cn':
            return date_obj.strftime("%Y.%m")
        return f"{date_obj.strftime('%b')}. {date_obj.strftime('%Y')}"
    except ValueError:
        return date_str

def linked_supervisor(entry):
    """Escaped supervisor text, each name in supervisorUrls (PDF only) turned into a link."""
    text = escape_latex(entry.get('supervisor', ''))
    for person, url in entry.get('supervisorUrls', {}).items():
        person = escape_latex(person)
        if person not in text:
            sys.exit(f"supervisorUrls name \"{person}\" is not in supervisor \"{text}\"")
        text = text.replace(person, f"\\href{{{url}}}{{{person}}}")
    return text

def linked_supervisor_cn(entry):
    """Chinese form: 'Assoc. Prof. Kaan Akşit' -> 'Kaan Akşit 副教授', names joined by '、', linked as in English."""
    urls = entry.get('supervisorUrls', {})
    people = [p.strip() for p in entry.get('supervisor', '').split(' and ') if p.strip()]
    for person in urls:
        if person not in people:
            sys.exit(f"supervisorUrls name \"{person}\" is not in supervisor \"{entry.get('supervisor', '')}\"")
    out = []
    for person in people:
        name, title = person, ''
        for en, zh in TITLES_CN:
            if person.startswith(en):
                name, title = person[len(en):], zh
                break
        text = escape_latex(name)
        if person in urls:
            text = f"\\href{{{urls[person]}}}{{{text}}}"
        out.append(f"{text} {title}" if title else text)
    return '、'.join(out)

def sort_publications(publications, owner):
    """PDF order: papers where `owner` is first author come first, then the rest, each newest first.
    releaseDate holds only the year (the website shows it), so releaseMonth (PDF only) orders
    papers of the same group and year. It is required whenever such a tie exists."""
    def group_year(pub):
        return (not pub.get('firstAuthor', '').startswith(owner), -int(pub['releaseDate'][:4]))

    counts = Counter(group_year(p) for p in publications)
    missing = [p['name'] for p in publications if counts[group_year(p)] > 1 and 'releaseMonth' not in p]
    if missing:
        sys.exit("Add \"releaseMonth\" to resume.json for these publications (same year as another one):\n  "
                 + "\n  ".join(missing))
    return sorted(publications, key=lambda p: group_year(p) + (-int(p.get('releaseMonth', '0')),))

def preamble(lang):
    """Document class and packages. The two languages share spacing so they look alike."""
    if lang == 'cn':
        head = r"""\documentclass[10pt,a4paper]{article}
\usepackage[fontset=windows,scheme=plain]{ctex}
\setmainfont{Times New Roman}
\setCJKmainfont{SimSun}[BoldFont=Microsoft YaHei Bold, ItalicFont=KaiTi]
% Chinese glyphs hang below the baseline where the English all-caps headings do not;
% without this every section rule sits about 5pt lower and the CV runs onto a second page
\newcommand{\cvheading}[1]{\raisebox{0pt}[\height][0pt]{#1}}
% the section rule follows a Chinese heading with an extra \parskip; take it back out
\newcommand{\cvrulegap}{\vspace{-\parskip}}
% Chinese reads best with more leading than English: a touch smaller type, looser lines
\renewcommand{\normalsize}{\fontsize{""" + CN_FONT[0] + "}{" + CN_FONT[1] + r"""}\selectfont}
"""
    else:
        head = r"""\documentclass[10pt,a4paper]{article}
\usepackage[utf8]{inputenc}
\usepackage{mathptmx}
"""
    return head + r"""\usepackage[margin=0.3in]{geometry}
\usepackage{xcolor}
\usepackage{hyperref}
\usepackage{fontawesome5}
\usepackage{enumitem}
\usepackage{titlesec}
\usepackage{parskip}

\hypersetup{
    colorlinks=true,
    linkcolor=blue,
    urlcolor=blue,
    citecolor=blue
}

\definecolor{venue}{RGB}{140,20,20}

\providecommand{\cvheading}[1]{#1}
\providecommand{\cvrulegap}{}
\titleformat{\section}{\normalfont\large\bfseries}{\thesection}{1em}{\cvheading}[\cvrulegap\titlerule]
\titlespacing*{\section}{0pt}{9pt}{5pt}

\setlength{\parindent}{0pt}
\setlength{\parskip}{4pt}
\setlist{nosep, leftmargin=*, itemsep=0pt, topsep=0pt, parsep=3pt}

\pagestyle{empty}

\begin{document}
\normalsize
"""

def generate_latex(json_data, lang='en', cn=None):
    """Generate the LaTeX document from resume.json; `cn` is resume_cn.json when lang is 'cn'."""
    L = LABELS[lang]
    missing = []

    def T(text):
        """Chinese wording of an English string from resume.json (unchanged in English)."""
        if lang != 'cn' or not text:
            return text
        if text not in cn['text']:
            missing.append(text)
            return text
        return cn['text'][text]

    def E(text):
        return escape_latex(T(text))

    def date_range(start, end):
        start, end = format_date(start, lang), format_date(end or 'Now', lang)
        dash = ' -- ' if lang == 'cn' else ' - '
        return f"{start}{dash}{end}" if start else end

    def supervisor_note(entry, label):
        if lang == 'cn':
            sup = linked_supervisor_cn(entry)
            return f"（{L['supervisor']}：{sup}）" if sup else ""
        sup = linked_supervisor(entry)
        return f" ({label}: {sup})" if sup else ""

    basics = json_data.get('basics', {})
    education = json_data.get('education', [])
    work = json_data.get('work', [])
    publications = json_data.get('publications', [])
    languages = json_data.get('languages', [])
    additional_languages = json_data.get('additionalLanguages', [])

    name = basics.get('name', '')
    email = basics.get('email', '')
    profiles = basics.get('profiles', [])
    header_name = cn['name'] if lang == 'cn' else escape_latex(name)

    google_scholar = next((p['url'] for p in profiles if p['network'] == 'Google Scholar'), '')
    github = next((p['url'] for p in profiles if p['network'] == 'GitHub'), '')
    website = next((p['url'] for p in profiles if p['network'] == 'Website'), '')

    links = [
        (r'\faGraduationCap', google_scholar, L['scholar']),
        (r'\faGithub', github, L['github']),
        (r'\faGlobe', website, L['website']),
    ]
    contacts = [f'\\faEnvelope~{escape_latex(email)}'] + [
        f'{icon}~\\href{{{url}}}{{{text}}}' for icon, url, text in links if url
    ]
    contact_line = r' \enspace\textcolor{gray}{\textbar}\enspace '.join(contacts)
    bar = r'\enspace\textcolor{gray}{\textbar}\enspace '

    latex_content = preamble(lang) + r"""
\begin{center}
{\LARGE \textbf{""" + header_name + r"""}}\\[0.3em]
""" + contact_line + r"""
\end{center}

\section*{""" + L['education'] + "}\n"

    for edu in education:
        study_type_raw = edu.get('studyType', '')
        institution = E(edu.get('institution', ''))
        study_type = E(study_type_raw)
        area = E(edu.get('area', ''))
        location = E(edu.get('location', ''))
        score = E(edu.get('score', ''))
        courses = edu.get('courses', [])

        latex_content += f"""\\textbf{{{study_type}}} \\hfill \\textbf{{{date_range(edu.get('startDate', ''), edu.get('endDate', 'Now'))}}} \\\\
"""
        # the supervisor sits after the institution, as in work entries (Ph.D. calls it Mentor)
        label = L['mentor'] if courses else L['supervisor']
        latex_content += f"""\\textbf{{{institution}}}{supervisor_note(edu, label)} \\hfill \\textbf{{{location}}}"""

        if courses:
            sep = '、' if lang == 'cn' else ', '
            end = '。' if lang == 'cn' else '.'
            latex_content += f"""\\begin{{itemize}}
\\item \\textbf{{{L['core_fields']}}}{L['colon']}{sep.join(E(c) for c in courses)}{end}
"""
            if 'Ph.D' in study_type_raw or 'candidate' in study_type_raw.lower():
                latex_content += f"""\\item \\textbf{{{L['thesis']}}}{L['colon']}{area}{end}
"""
            latex_content += "\\end{itemize}\n\n"
        else:
            # result and dissertation share one line, split by the gray bar of the contact line
            end = '' if lang == 'cn' else '.'
            latex_content += f"""\\begin{{itemize}}
\\item \\textbf{{{L['result']}}}{L['colon']}{score}{bar}\\textbf{{{L['dissertation']}}}{L['colon']}{area}{end}
\\end{{itemize}}

"""

    latex_content += f"\\section*{{{L['work']}}}\n"

    for job in work:
        company_name = E(job.get('name', ''))
        position = E(job.get('position', ''))
        location = E(job.get('location', ''))
        description = [E(line.strip()) for line in job.get('description', [])]

        latex_content += f"""\\textbf{{{position}}} \\hfill \\textbf{{{date_range(job.get('startDate', ''), job.get('endDate', 'Now'))}}} \\\\
"""
        label = L['supervisors'] if " and " in job.get('supervisor', '') else L['supervisor']
        latex_content += f"""{company_name}{supervisor_note(job, label)} \\hfill \\textbf{{{location}}}"""

        if description:
            items = ''.join(f"\\item {line}\n" for line in description)
            latex_content += f"\n\\begin{{itemize}}\n{items}\\end{{itemize}}"
        latex_content += "\n\n"

    latex_content += f"""\\section*{{{L['publications']}}}
\\begin{{enumerate}}[label={{[\\arabic*]}}, leftmargin=*, before=\\raggedright]
"""

    user_name_clean = re.sub(r'\s*\([^)]*\)\s*', ' ', name).strip()
    escaped_user_name = escape_latex(user_name_clean)

    for pub in sort_publications(publications, user_name_clean):
        first_author = escape_latex(pub.get('firstAuthor', ''))
        other_authors = escape_latex(pub.get('otherAuthors', ''))
        title = escape_latex(pub.get('name', ''))
        venue = escape_latex(pub.get('publisher', '').strip())
        status = pub.get('status', '')
        url = pub.get('url', '')

        # bold the CV owner's name, keeping any equal-contribution mark
        authors = re.sub(
            re.escape(escaped_user_name) + r'(?:[\*\u2217\u2020\u2021\u00a7\u00b6])*',
            lambda m: f"\\textbf{{{m.group(0)}}}",
            f"{first_author}, {other_authors}",
        )

        # \mbox keeps the venue on one line so it reads as one unit
        latex_content += f"""\\item {authors}. \\textit{{{title}}}. \\mbox{{\\textcolor{{venue}}{{\\textbf{{{venue}}}}}}}"""
        if status:
            latex_content += (f"（{E(status)}）" if lang == 'cn' else f""" \\textit{{({escape_latex(status)})}}""")
        if url:
            latex_content += (f"（\\href{{{url}}}{{主页}}）" if lang == 'cn'
                              else f""" (\\href{{{url}}}{{Web}})""")
        latex_content += "\n"

    latex_content += f"""\\end{{enumerate}}

\\section*{{{L['hobbies_skills']}}}
"""

    if lang == 'cn':
        lang_list = [f"{T(l.get('language', ''))}（{T(l.get('fluency', ''))}）" for l in languages + additional_languages]
        lang_text = '、'.join(escape_latex(l) for l in lang_list) + '。'
    else:
        lang_list = [f"{l.get('language', '')} ({l.get('fluency', '').lower()})" for l in languages]
        lang_list += [f"{l.get('language', '')} ({l.get('fluency', '')})" for l in additional_languages]
        lang_text = ', '.join(escape_latex(l) for l in lang_list) + '.'
    latex_content += (
        f"\\textbf{{{L['hobbies']}}}{L['colon']}{L['hobbies_text']}"
        f" \\hfill \\textbf{{{L['languages']}}}{L['colon']}{lang_text}\n"
    )

    latex_content += r"""
\end{document}
"""

    if missing:
        sys.exit("Add these strings to \"text\" in resume_cn.json (English -> Chinese):\n  "
                 + "\n  ".join(dict.fromkeys(missing)))

    return latex_content

def pdf_pages(pdf_file):
    """Page count of a PDF: pdfinfo when installed (it reads xelatex's compressed PDFs), else its page objects."""
    try:
        out = subprocess.run(['pdfinfo', pdf_file], capture_output=True, text=True).stdout
        return int(re.search(r'Pages:\s*(\d+)', out).group(1))
    except (OSError, AttributeError):
        with open(pdf_file, 'rb') as f:
            return len(re.findall(rb'/Type\s*/Page[^s]', f.read()))

def compile_latex(tex_content, output_name='cv', engine='pdflatex'):
    """Compile LaTeX to PDF"""
    tex_file = f'{output_name}.tex'

    with open(tex_file, 'w', encoding='utf-8') as f:
        f.write(tex_content)

    print(f"Generated {tex_file}")

    try:
        output_dir = os.path.dirname(os.path.abspath(output_name))
        os.makedirs(output_dir, exist_ok=True)

        # two runs so hyperref settles; MiKTeX can be slow on its first run
        for _ in range(2):
            result = subprocess.run(
                [engine, f'-output-directory={output_dir}', '-interaction=nonstopmode', tex_file],
                capture_output=True,
                text=True,
                encoding='utf-8',
                errors='replace',
                timeout=300
            )
            if result.returncode != 0:
                print("LaTeX compilation failed:")
                print(result.stdout[-3000:])
                print(result.stderr)
                return False

        for ext in ['.aux', '.log', '.out']:
            try:
                os.remove(f'{output_name}{ext}')
            except OSError:
                pass

        pages = pdf_pages(f'{output_name}.pdf')
        print(f"Successfully generated {output_name}.pdf ({pages} page{'s' if pages != 1 else ''})")
        if pages > 1:
            print("Warning: the CV runs past one page.")
        return True

    except subprocess.TimeoutExpired:
        print("LaTeX compilation timed out")
        return False
    except FileNotFoundError:
        print(f"Error: {engine} not found. Please install TeX Live or MiKTeX.")
        return False

def main():
    langs = ['en', 'cn']
    if '--lang' in sys.argv:
        langs = [sys.argv[sys.argv.index('--lang') + 1]]

    # paths are relative to this script, so it runs from any folder
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, 'resume.json'), 'r', encoding='utf-8') as f:
        data = json.load(f)

    builds = {
        'en': ('../pdf/my_resume', 'pdflatex', None),
        'cn': ('../pdf/my_resume_cn', 'xelatex', 'resume_cn.json'),
    }
    for lang in langs:
        output_name, engine, cn_file = builds[lang]
        cn = None
        if cn_file:
            with open(os.path.join(here, cn_file), 'r', encoding='utf-8') as f:
                cn = json.load(f)
        output_name = os.path.normpath(os.path.join(here, output_name))
        if not compile_latex(generate_latex(data, lang, cn), output_name, engine):
            print(f"Failed to generate {output_name}.pdf")
            sys.exit(1)

if __name__ == '__main__':
    main()
