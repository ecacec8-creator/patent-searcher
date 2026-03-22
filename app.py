import os
import urllib.request
import urllib.parse
import json
import re
from flask import Flask, request, jsonify, render_template

try:
    from kiwipiepy import Kiwi
    kiwi = Kiwi()
except ImportError:
    kiwi = None
    print("WARNING: Kiwipiepy not installed. Korean noun extraction will be basic.")

try:
    from deep_translator import GoogleTranslator
except ImportError:
    GoogleTranslator = None
    print("WARNING: deep-translator not installed. Auto-translation disabled.")

app = Flask(__name__)

STOP_WORDS = {
    # Korean Custom
    '발명', '시스템', '방법', '장치', '구성', '목적', '단계', '특징', '포함', '수단', 
    '부분', '부재', '형성', '상기', '일단', '타단', '복수', '일측', '타측', '저면', 
    '상면', '내면', '외면', '전면', '후면', '도면', '설명', '도면부호', '참조', '실시', '실시예',
    '제1', '제2', '제3', '제4', '제5',
    # English Custom (Common patent words)
    'method', 'system', 'apparatus', 'device', 'wherein', 'said', 'thereof', 'further',
    'having', 'including', 'includes', 'provided', 'configured', 'step', 'steps', 'means',
    'comprising', 'comprises', 'consisting', 'plurality', 'least', 'one', 'two', 'first', 'second', 'third',
    'feature', 'element', 'part', 'portion', 'according', 'claim', 'claims', 'invention', 'present',
    'the', 'and', 'or', 'for', 'with', 'which', 'that', 'from', 'this', 'these', 'those', 'such', 'into'
}

def extract_keywords(text):
    has_korean = bool(re.search(r'[가-힣]', text))
    
    keywords = []
    if has_korean and kiwi is not None:
        # 한국어 텍스트일 때 전문 형태소 분석기(Kiwi) 사용
        tokens = kiwi.tokenize(text)
        for t in tokens:
            # NNG(일반명사), NNP(고유명사), SL(알파벳/영어) 만 선별
            if t.tag in ('NNG', 'NNP', 'SL') and len(t.form) > 1:
                form_lower = t.form.lower()
                if form_lower not in STOP_WORDS and not form_lower.isdigit():
                    keywords.append(form_lower)
    else:
        # 영어 기반의 텍스트이거나 정규식 Fallback
        clean_text = re.sub(r'[.,()[\]{}"\'`;:!@#$%^&*?_~=+<>\\/-]', ' ', text.lower())
        words = clean_text.split()
        for w in words:
            if len(w) > 2 and w not in STOP_WORDS and not w.isdigit():
                keywords.append(w)
                
    # 중복 단어 제거 (단어의 등장 순서 유지)
    unique_kw = []
    for k in keywords:
        if k not in unique_kw:
            unique_kw.append(k)
            
    # 구글 검색 매칭 효율성 극대화를 위해 상위 15개 핵심어로 제한
    return " ".join(unique_kw[:15])

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/search', methods=['POST'])
def api_search():
    data = request.json or {}
    text = data.get('text', '')
    country = data.get('country', 'KR')
    
    if not text:
        return jsonify({"status": "error", "message": "No query provided"}), 400

    # 브라우저 대신 안전하고 강력한 파이썬 환경에서 키워드 추출
    keywords = extract_keywords(text)
    if not keywords:
         return jsonify({"status": "error", "message": "추출할 핵심 명사 키워드가 없습니다."}), 400
         
    # 국가별 구글 번역 타겟 언어 매핑
    lang_map = {
        'KR': 'ko', 'US': 'en', 'EP': 'en', 'WO': 'en',
        'JP': 'ja', 'CN': 'zh-CN'
    }
    target_lang = lang_map.get(country, 'en')
    search_keywords = keywords
    
    # 한국어가 포함되어 있고 타겟 국가가 한국이 아닌 경우, 자동 번역기 가동
    if GoogleTranslator is not None and bool(re.search(r'[가-힣]', keywords)) and target_lang != 'ko':
        try:
            translator = GoogleTranslator(source='ko', target=target_lang)
            translated = translator.translate(keywords)
            if translated:
                search_keywords = translated
        except Exception as e:
            print("Translation error:", e)

    # 구글 특허 XHR API의 정확한 문법: q=번역된키워드&country=국가코드
    url = f"https://patents.google.com/xhr/query?url=q%3D{urllib.parse.quote(search_keywords)}%26country%3D{country}"
    
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept': 'application/json'
    }
    
    req = urllib.request.Request(url, headers=headers)
    try:
        response = urllib.request.urlopen(req)
        resp_data = json.loads(response.read().decode('utf-8'))
        
        patents = []
        if 'results' in resp_data and 'cluster' in resp_data['results'] and len(resp_data['results']['cluster']) > 0:
            results = resp_data['results']['cluster'][0].get('result', [])
            
            for p in results[:5]: 
                patent_id = p.get('id', '')
                clean_id = patent_id.replace("patent/", "").split("/")[0]
                
                title = p.get('patent', {}).get('title', '제목 없음').replace('<b>', '').replace('</b>', '')
                snippet = p.get('patent', {}).get('snippet', '요약 텍스트가 없습니다.').replace('<b>', '').replace('</b>', '')
                link = f"https://patents.google.com/patent/{clean_id}/en"
                
                patents.append({
                    "id": clean_id,
                    "title": title.strip(),
                    "snippet": snippet.strip(),
                    "url": link
                })
        
        return jsonify({
            "status": "success", 
            "results": patents,
            "extracted_keywords": search_keywords,
            "original_keywords": keywords
        })
        
    except Exception as e:
        print(f"Error fetching from Google Patents: {e}")
        return jsonify({"status": "error", "message": "구글 서버 통신 중 오류 발생"}), 500

if __name__ == '__main__':
    print("="*60)
    print("[SUCCESS] Local patent server started w/ Kiwipiepy!")
    print("Open your browser to: http://localhost:5000")
    print("="*60)
    app.run(port=5000)
