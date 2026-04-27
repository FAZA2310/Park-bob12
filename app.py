import os
import uuid
from datetime import datetime
from flask import (Flask, render_template, request, redirect, url_for,
                   flash, jsonify, session)
from flask_socketio import SocketIO, emit, join_room, leave_room
from flask_login import (LoginManager, login_user, logout_user,
                         login_required, current_user)
from werkzeug.utils import secure_filename
from models import db, User, Post, Comment, SiteSettings

# ─────────────────────────── App Setup ────────────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')
ALLOWED_IMG = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
ALLOWED_VID = {'mp4', 'webm', 'mov', 'avi'}
ALLOWED_DOC = {'pdf', 'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx'}
ALLOWED_ALL = ALLOWED_IMG | ALLOWED_VID | ALLOWED_DOC

app = Flask(__name__)
app.config['SECRET_KEY'] = 'boukhedra_mine_cafe_secret_2024'
app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{os.path.join(BASE_DIR, "db.sqlite")}'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 100 * 1024 * 1024  # 100 MB

db.init_app(app)
socketio = SocketIO(app, cors_allowed_origins='*', async_mode='threading')

login_manager = LoginManager(app)
login_manager.login_view = 'login'

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


# ─────────────────────────── Helpers ──────────────────────────────
def allowed_file(filename, allowed=ALLOWED_ALL):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in allowed


def get_media_type(filename):
    ext = filename.rsplit('.', 1)[1].lower() if '.' in filename else ''
    if ext in ALLOWED_IMG:
        return 'image'
    if ext in ALLOWED_VID:
        return 'video'
    if ext in ALLOWED_DOC:
        return 'document'
    return 'other'


def save_uploaded_file(file_obj):
    """Save uploaded file, return (url_path, media_type)."""
    if not file_obj or file_obj.filename == '':
        return '', ''
    if allowed_file(file_obj.filename):
        ext = file_obj.filename.rsplit('.', 1)[1].lower()
        fname = f"{uuid.uuid4().hex}.{ext}"
        fpath = os.path.join(UPLOAD_FOLDER, fname)
        file_obj.save(fpath)
        return f'/uploads/{fname}', get_media_type(fname)
    return '', ''


@app.route('/uploads/<path:filename>')
def serve_upload(filename):
    from flask import send_from_directory
    return send_from_directory(UPLOAD_FOLDER, filename)


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


def init_db():
    with app.app_context():
        db.create_all()
        # Create default admin if none exists
        if not User.query.filter_by(role='admin').first():
            admin = User(username='admin', role='admin', can_post=True)
            admin.set_password('admin123')
            db.session.add(admin)
        # Create default site settings
        SiteSettings.get()
        db.session.commit()


# ─────────────────────────── Routes ───────────────────────────────

@app.route('/')
def index():
    settings = SiteSettings.get()
    pending_count = 0
    if current_user.is_authenticated and current_user.is_admin:
        pending_count = User.query.filter_by(role='pending').count()
    return render_template('index.html', settings=settings,
                           pending_count=pending_count)


# ── Auth ──
@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    error = None
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'login':
            u = User.query.filter_by(username=request.form['username']).first()
            if u and u.check_password(request.form['password']):
                if u.role == 'pending':
                    error = 'طلبك لا يزال قيد المراجعة. انتظر موافقة المسؤول.'
                else:
                    login_user(u, remember=True)
                    return redirect(request.args.get('next') or url_for('index'))
            else:
                error = 'اسم المستخدم أو كلمة المرور غير صحيحة.'
        elif action == 'register':
            if User.query.filter_by(username=request.form['username']).first():
                error = 'اسم المستخدم موجود بالفعل.'
            else:
                u = User(username=request.form['username'])
                u.set_password(request.form['password'])
                db.session.add(u)
                db.session.commit()
                flash('تم إرسال طلب انضمامك! انتظر موافقة المسؤول.', 'success')
                return redirect(url_for('login'))
    settings = SiteSettings.get()
    return render_template('login.html', settings=settings, error=error)


@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('index'))


# ── News / Posts ──
@app.route('/news')
def news():
    settings = SiteSettings.get()
    posts = Post.query.order_by(Post.created_at.desc()).all()
    can_post = (current_user.is_authenticated and
                (current_user.can_post or current_user.is_admin))
    return render_template('news.html', settings=settings,
                           posts=posts, can_post=can_post)


@app.route('/news/post', methods=['POST'])
@login_required
def create_post():
    if not (current_user.can_post or current_user.is_admin):
        return jsonify({'error': 'غير مصرح لك بالنشر'}), 403

    content = request.form.get('content', '').strip()
    media_url, media_type = '', ''

    # Check for URL media
    url_media = request.form.get('media_url', '').strip()
    if url_media:
        media_url = url_media
        media_type = 'url'

    # Check for file upload
    if 'media_file' in request.files:
        f = request.files['media_file']
        if f and f.filename:
            media_url, media_type = save_uploaded_file(f)

    if not content and not media_url:
        return jsonify({'error': 'المنشور فارغ'}), 400

    post = Post(author_id=current_user.id, content=content,
                media_url=media_url, media_type=media_type)
    db.session.add(post)
    db.session.commit()
    return jsonify({'success': True, 'post_id': post.id})


@app.route('/news/comment', methods=['POST'])
def add_comment():
    data = request.json
    post_id = data.get('post_id')
    content = data.get('content', '').strip()
    if not post_id or not content:
        return jsonify({'error': 'بيانات ناقصة'}), 400

    post = Post.query.get_or_404(post_id)
    author_name = (current_user.username if current_user.is_authenticated
                   else data.get('author_name', 'زائر'))
    author_id = current_user.id if current_user.is_authenticated else None

    comment = Comment(post_id=post.id, content=content,
                      author_name=author_name, author_id=author_id)
    db.session.add(comment)
    db.session.commit()
    return jsonify({
        'success': True,
        'id': comment.id,
        'author_name': comment.author_name,
        'content': comment.content,
        'created_at': comment.created_at.strftime('%H:%M - %d/%m/%Y')
    })


@app.route('/news/delete/<int:post_id>', methods=['DELETE'])
@login_required
def delete_post(post_id):
    post = Post.query.get_or_404(post_id)
    if not current_user.is_admin and post.author_id != current_user.id:
        return jsonify({'error': 'غير مصرح'}), 403
    db.session.delete(post)
    db.session.commit()
    return jsonify({'success': True})


# ── Chess ──
@app.route('/chess')
def chess():
    if not current_user.is_authenticated:
        return redirect(url_for('login', next='/chess'))
    if current_user.is_pending:
        flash('يجب أن يوافق المسؤول على طلبك أولاً.', 'warning')
        return redirect(url_for('index'))
    settings = SiteSettings.get()
    return render_template('chess.html', settings=settings)


# ── Chat ──
@app.route('/chat')
def chat():
    if not current_user.is_authenticated:
        return redirect(url_for('login', next='/chat'))
    if current_user.is_pending:
        flash('يجب أن يوافق المسؤول على طلبك أولاً.', 'warning')
        return redirect(url_for('index'))
    settings = SiteSettings.get()
    return render_template('chat.html', settings=settings)


# ── Admin ──
@app.route('/admin')
@login_required
def admin():
    if not current_user.is_admin:
        return redirect(url_for('index'))
    settings = SiteSettings.get()
    pending_users = User.query.filter_by(role='pending').all()
    members = User.query.filter(User.role != 'pending').all()
    total_posts = Post.query.count()
    return render_template('admin.html', settings=settings,
                           pending_users=pending_users, members=members,
                           total_posts=total_posts)


@app.route('/admin/settings', methods=['POST'])
@login_required
def update_settings():
    if not current_user.is_admin:
        return jsonify({'error': 'غير مصرح'}), 403
    s = SiteSettings.get()
    data = request.form

    if 'site_name' in data:
        s.site_name = data['site_name']
    if 'color_theme' in data:
        s.color_theme = data['color_theme']
    if 'icon_style' in data:
        s.icon_style = data['icon_style']
    if 'cover_url' in data and data['cover_url']:
        s.cover_url = data['cover_url']
        s.cover_type = 'image'

    # File uploads for cover and logo
    if 'cover_file' in request.files:
        f = request.files['cover_file']
        if f and f.filename:
            url, mtype = save_uploaded_file(f)
            s.cover_url = url
            s.cover_type = mtype if mtype in ('image', 'video') else 'image'

    if 'logo_file' in request.files:
        f = request.files['logo_file']
        if f and f.filename:
            url, _ = save_uploaded_file(f)
            s.logo_url = url

    if 'logo_url' in data and data['logo_url']:
        s.logo_url = data['logo_url']

    db.session.commit()
    return jsonify({'success': True,
                    'site_name': s.site_name,
                    'color_theme': s.color_theme})


@app.route('/admin/user/<int:user_id>/approve', methods=['POST'])
@login_required
def approve_user(user_id):
    if not current_user.is_admin:
        return jsonify({'error': 'غير مصرح'}), 403
    u = User.query.get_or_404(user_id)
    u.role = 'member'
    db.session.commit()
    return jsonify({'success': True})


@app.route('/admin/user/<int:user_id>/reject', methods=['DELETE'])
@login_required
def reject_user(user_id):
    if not current_user.is_admin:
        return jsonify({'error': 'غير مصرح'}), 403
    u = User.query.get_or_404(user_id)
    db.session.delete(u)
    db.session.commit()
    return jsonify({'success': True})


@app.route('/admin/user/<int:user_id>/toggle_post', methods=['POST'])
@login_required
def toggle_post(user_id):
    if not current_user.is_admin:
        return jsonify({'error': 'غير مصرح'}), 403
    u = User.query.get_or_404(user_id)
    u.can_post = not u.can_post
    db.session.commit()
    return jsonify({'success': True, 'can_post': u.can_post})


# API: invite link
@app.route('/api/invite_url')
def invite_url():
    base = request.host_url.rstrip('/')
    return jsonify({'url': base})


# API: pending users list (admin only)
@app.route('/api/pending_users')
@login_required
def api_pending_users():
    if not current_user.is_admin:
        return jsonify([])
    users = User.query.filter_by(role='pending').all()
    return jsonify([{'id': u.id, 'username': u.username,
                     'joined_at': u.joined_at.strftime('%d/%m/%Y')} for u in users])


# ──────────────────── Socket.IO — Chess ────────────────────────────
chess_lobby = {}        # sid -> {username, room}
chess_rooms = {}        # room_id -> {white: sid, black: sid, spectators: [], fen: str}


@socketio.on('connect', namespace='/chess')
def chess_connect():
    pass


@socketio.on('join_lobby', namespace='/chess')
def chess_join_lobby(data):
    username = data.get('username', 'لاعب')
    chess_lobby[request.sid] = {'username': username, 'room': None}
    broadcast_lobby()


@socketio.on('disconnect', namespace='/chess')
def chess_disconnect():
    if request.sid in chess_lobby:
        info = chess_lobby.pop(request.sid)
        room_id = info.get('room')
        if room_id and room_id in chess_rooms:
            rm = chess_rooms[room_id]
            if request.sid in rm.get('spectators', []):
                rm['spectators'].remove(request.sid)
            elif request.sid in (rm.get('white'), rm.get('black')):
                emit('game_over', {'reason': 'opponent_left'}, room=room_id, namespace='/chess')
                del chess_rooms[room_id]
    broadcast_lobby()


@socketio.on('challenge', namespace='/chess')
def chess_challenge(data):
    target_sid = data.get('target_sid')
    challenger = chess_lobby.get(request.sid, {}).get('username', '؟')
    emit('challenge_request', {'from_sid': request.sid, 'from_name': challenger},
         room=target_sid, namespace='/chess')


@socketio.on('accept_challenge', namespace='/chess')
def chess_accept(data):
    challenger_sid = data.get('from_sid')
    room_id = f"chess_{uuid.uuid4().hex[:8]}"
    chess_rooms[room_id] = {
        'white': challenger_sid,
        'black': request.sid,
        'spectators': [],
        'fen': 'start',
        'chat': []
    }
    chess_lobby[request.sid]['room'] = room_id
    if challenger_sid in chess_lobby:
        chess_lobby[challenger_sid]['room'] = room_id
    join_room(room_id, sid=request.sid, namespace='/chess')
    join_room(room_id, sid=challenger_sid, namespace='/chess')
    emit('game_start', {
        'room_id': room_id,
        'white': chess_lobby.get(challenger_sid, {}).get('username', '؟'),
        'black': chess_lobby.get(request.sid, {}).get('username', '؟'),
        'your_color': 'black'
    }, room=request.sid, namespace='/chess')
    emit('game_start', {
        'room_id': room_id,
        'white': chess_lobby.get(challenger_sid, {}).get('username', '؟'),
        'black': chess_lobby.get(request.sid, {}).get('username', '؟'),
        'your_color': 'white'
    }, room=challenger_sid, namespace='/chess')
    broadcast_lobby()


@socketio.on('spectate', namespace='/chess')
def chess_spectate(data):
    room_id = data.get('room_id')
    if room_id in chess_rooms:
        join_room(room_id, namespace='/chess')
        chess_rooms[room_id]['spectators'].append(request.sid)
        fen = chess_rooms[room_id].get('fen', 'start')
        emit('spectate_join', {'fen': fen, 'room_id': room_id}, room=request.sid, namespace='/chess')


@socketio.on('move', namespace='/chess')
def chess_move(data):
    room_id = data.get('room_id')
    move = data.get('move')
    fen = data.get('fen')
    if room_id in chess_rooms:
        chess_rooms[room_id]['fen'] = fen
        emit('opponent_move', {'move': move, 'fen': fen}, room=room_id, namespace='/chess', include_self=False)


@socketio.on('chess_chat', namespace='/chess')
def chess_chat(data):
    room_id = data.get('room_id')
    msg = data.get('msg', '')
    username = chess_lobby.get(request.sid, {}).get('username', '؟')
    if room_id:
        emit('chess_chat_msg', {'user': username, 'msg': msg}, room=room_id, namespace='/chess')


@socketio.on('game_over_resign', namespace='/chess')
def chess_resign(data):
    room_id = data.get('room_id')
    if room_id and room_id in chess_rooms:
        emit('game_over', {'reason': 'resign'}, room=room_id, namespace='/chess')
        del chess_rooms[room_id]
        broadcast_lobby()


def broadcast_lobby():
    lobby_data = []
    for sid, info in chess_lobby.items():
        lobby_data.append({
            'sid': sid,
            'username': info['username'],
            'in_game': info.get('room') is not None
        })
    # active rooms
    rooms_data = []
    for room_id, rm in chess_rooms.items():
        w_sid = rm.get('white')
        b_sid = rm.get('black')
        rooms_data.append({
            'room_id': room_id,
            'white': chess_lobby.get(w_sid, {}).get('username', '؟'),
            'black': chess_lobby.get(b_sid, {}).get('username', '؟'),
            'spectators': len(rm.get('spectators', []))
        })
    emit('lobby_update', {'players': lobby_data, 'rooms': rooms_data},
         broadcast=True, namespace='/chess')


# ──────────────────── Socket.IO — Chat ────────────────────────────
chat_users = {}    # sid -> {username, peer_id}


@socketio.on('connect', namespace='/chat')
def chat_connect():
    pass


@socketio.on('join_chat', namespace='/chat')
def on_join_chat(data):
    username = data.get('username', 'عضو')
    peer_id = data.get('peer_id', '')
    chat_users[request.sid] = {'username': username, 'peer_id': peer_id}
    emit('system_msg', {'msg': f'{username} rejoignit la salle'}, broadcast=True, namespace='/chat')
    broadcast_chat_users()


@socketio.on('disconnect', namespace='/chat')
def on_chat_disconnect():
    if request.sid in chat_users:
        uname = chat_users[request.sid]['username']
        del chat_users[request.sid]
        emit('system_msg', {'msg': f'{uname} quitta la salle'}, broadcast=True, namespace='/chat')
        emit('peer_left', {'peer_id': chat_users.get(request.sid, {}).get('peer_id', '')},
             broadcast=True, namespace='/chat')
        broadcast_chat_users()


@socketio.on('chat_msg', namespace='/chat')
def on_chat_msg(data):
    username = chat_users.get(request.sid, {}).get('username', 'عضو')
    emit('chat_msg', {'user': username, 'msg': data.get('msg', '')},
         broadcast=True, namespace='/chat')


@socketio.on('peer_ready', namespace='/chat')
def on_peer_ready(data):
    peer_id = data.get('peer_id', '')
    username = chat_users.get(request.sid, {}).get('username', 'عضو')
    if request.sid in chat_users:
        chat_users[request.sid]['peer_id'] = peer_id
    # Notify all others of the new peer
    emit('new_peer', {'peer_id': peer_id, 'username': username},
         broadcast=True, include_self=False, namespace='/chat')
    # Send existing peers to the new joiner
    existing = [
        {'peer_id': v['peer_id'], 'username': v['username']}
        for sid, v in chat_users.items()
        if sid != request.sid and v.get('peer_id')
    ]
    emit('existing_peers', existing, room=request.sid, namespace='/chat')


def broadcast_chat_users():
    users = [{'username': v['username'], 'peer_id': v.get('peer_id', '')}
             for v in chat_users.values()]
    emit('users_update', users, broadcast=True, namespace='/chat')


# ─────────────────────────── Main ─────────────────────────────────
if __name__ == '__main__':
    init_db()

    # ── فتح نفق عام عبر ngrok ────────────────────────────────────────
    try:
        from pyngrok import ngrok as _ngrok
        _tunnel = _ngrok.connect(5000, proto='http')
        public_url = _tunnel.public_url
        # تحديث إعداد قاعدة البيانات بالرابط العام
        with app.app_context():
            s = SiteSettings.get()
        print("\n" + "═" * 60)
        print("  🌐  الرابط العام لمشاركته مع الأصدقاء:")
        print(f"  👉  {public_url}")
        print("═" * 60 + "\n")
    except Exception as _e:
        print(f"[ngrok] تعذّر فتح النفق: {_e}")
        print("الموقع يعمل محلياً فقط على http://127.0.0.1:5000")
    # ─────────────────────────────────────────────────────────────────

    socketio.run(app, debug=False, host='0.0.0.0', port=5000, use_reloader=False, allow_unsafe_werkzeug=True)
