from flask import Flask, render_template, request
import sqlite3

app = Flask(__name__)

# --- 0. 关系字典 ---
RELATION_MAP = {
    # 亲属
    75: '父亲', 180: '儿子', 182: '女儿', 19: '妻子', 76: '母亲',
    63: '岳父', 332: '从兄', 325: '族弟', 163: '族子', 169: '妹妹',
    # 社交
    9: '好友', 17: '赏识', 14: '推荐', 16: '反对',
    23: '赠诗', 33: '作序', 4: '通信', 2: '同僚', 1: '师生'
}

# --- 1. 简繁转换 ---
try:
    import zhconv


    def to_simp(text):
        if not text: return ""
        return zhconv.convert(text, 'zh-cn')
except ImportError:
    def to_simp(text):
        return text if text else ""


def get_db_connection():
    conn = sqlite3.connect('cbdb.db')
    conn.row_factory = sqlite3.Row
    return conn


# --- 2. 核心查询 ---

def get_person_info(conn, name):
    sql = "SELECT c_personid, c_name_chn, c_birthyear, c_deathyear FROM BIOG_MAIN WHERE c_name_chn = ?"
    cursor = conn.execute(sql, (name,))
    row = cursor.fetchone()
    if row:
        return {
            'id': row['c_personid'],
            'name': to_simp(row['c_name_chn']),
            'life': f"{row['c_birthyear'] or '?'} - {row['c_deathyear'] or '?'}"
        }
    return None


def get_details(conn, person_id):
    info = {'native': '未知', 'offices': '暂无', 'writings': '暂无'}
    try:
        # 籍贯
        r1 = conn.execute(
            "SELECT C.c_name_chn FROM BIOG_ADDR_DATA A JOIN ADDR_CODES C ON A.c_addr_id=C.c_addr_id WHERE A.c_personid=? AND A.c_addr_type=1 LIMIT 1",
            (person_id,)).fetchone()
        if r1: info['native'] = to_simp(r1[0])

        # 官职
        rows = conn.execute(
            "SELECT O.c_office_chn FROM POSTED_TO_OFFICE_DATA P JOIN OFFICE_CODES O ON P.c_office_id=O.c_office_id WHERE P.c_personid=? LIMIT 5",
            (person_id,)).fetchall()
        if rows: info['offices'] = " ".join(list(set([to_simp(r[0]) for r in rows]))[:4])

        # 著作
        rows = conn.execute(
            "SELECT T.c_title_chn FROM BIOG_TEXT_DATA B JOIN TEXT_CODES T ON B.c_textid=T.c_textid WHERE B.c_personid=? LIMIT 5",
            (person_id,)).fetchall()
        if rows: info['writings'] = " ".join([f"《{to_simp(r[0])}》" for r in rows])
    except:
        pass
    return info


def get_trace(conn, person_id):
    points = []
    try:
        sql = """
            SELECT A.c_firstyear, C.c_name_chn, C.x_coord, C.y_coord 
            FROM BIOG_ADDR_DATA A, ADDR_CODES C 
            WHERE A.c_addr_id = C.c_addr_id AND A.c_personid = ? 
            AND C.x_coord != 0 ORDER BY A.c_firstyear
        """
        rows = conn.execute(sql, (person_id,)).fetchall()
        for r in rows:
            points.append({
                'year': r['c_firstyear'] or '',
                'name': to_simp(r['c_name_chn']),
                'lat': r['y_coord'],
                'lng': r['x_coord']
            })
    except:
        pass
    return points


def get_network(conn, person_id):
    nodes = []
    links = []
    seen = set()

    def add(target_id, cat, rel_code):
        if target_id in seen or target_id == 0: return
        res = conn.execute("SELECT c_name_chn FROM BIOG_MAIN WHERE c_personid=?", (target_id,)).fetchone()
        if res:
            name = to_simp(res[0])
            rel_str = RELATION_MAP.get(rel_code, '关联')
            nodes.append({"name": name, "category": cat, "val": rel_str})
            links.append({"source": "root", "target": name})
            seen.add(target_id)

    try:
        rows = conn.execute("SELECT c_kin_id, c_kin_code FROM KIN_DATA WHERE c_personid=? LIMIT 15",
                            (person_id,)).fetchall()
        for r in rows: add(r[0], 1, r[1])

        rows = conn.execute("SELECT c_assoc_id, c_assoc_code FROM ASSOC_DATA WHERE c_personid=? LIMIT 25",
                            (person_id,)).fetchall()
        for r in rows: add(r[0], 2, r[1])
    except:
        pass

    return {"nodes": nodes, "links": links}


# --- 路由 (🔥 修复跳转逻辑) ---

@app.route('/', methods=['GET', 'POST'])
def index():
    conn = get_db_connection()
    search_name = "李白"

    # 优先读取 POST (搜索框)，其次读取 GET (点击跳转)
    if request.method == 'POST':
        s = request.form.get('search_name', '')
        if s.strip(): search_name = s
    else:
        s = request.args.get('search_name', '')
        if s.strip(): search_name = s

    names = search_name.replace('，', ',').split(',')

    person_cards = []
    all_traces = []
    network_data = None

    colors = ['#d63031', '#0984e3', '#00b894']

    for i, n in enumerate(names):
        n = n.strip()
        if not n: continue

        p = get_person_info(conn, n)
        if p:
            color = colors[i % len(colors)]
            pid = p['id']

            detail = get_details(conn, pid)
            person_cards.append({
                'name': p['name'],
                'life': p['life'],
                'native': detail['native'],
                'offices': detail['offices'],
                'writings': detail['writings'],
                'color': color
            })

            pts = get_trace(conn, pid)
            if pts:
                all_traces.append({'name': p['name'], 'color': color, 'points': pts})

            if i == 0:
                raw = get_network(conn, pid)
                if raw['nodes']:
                    raw['nodes'].insert(0, {"name": p['name'], "category": 0, "val": "核心"})
                    final_links = [{"source": p['name'], "target": l['target']} for l in raw['links']]
                    network_data = {"nodes": raw['nodes'], "links": final_links}

    conn.close()
    return render_template('index.html',
                           search_value=search_name,
                           cards=person_cards,
                           traces=all_traces,
                           net=network_data)


if __name__ == '__main__':
    app.run(debug=True)