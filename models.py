from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime

db = SQLAlchemy()

class User(UserMixin, db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), default='pending')   # admin / member / pending
    can_post = db.Column(db.Boolean, default=False)
    avatar_url = db.Column(db.String(500), default='')
    joined_at = db.Column(db.DateTime, default=datetime.utcnow)

    posts = db.relationship('Post', backref='author', lazy=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self):
        return self.role == 'admin'

    @property
    def is_member(self):
        return self.role == 'member'

    @property
    def is_pending(self):
        return self.role == 'pending'


class Post(db.Model):
    __tablename__ = 'posts'
    id = db.Column(db.Integer, primary_key=True)
    author_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    content = db.Column(db.Text, default='')
    media_url = db.Column(db.String(500), default='')
    media_type = db.Column(db.String(20), default='')   # image / video / document / url
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    comments = db.relationship('Comment', backref='post', lazy=True, cascade='all, delete-orphan')


class Comment(db.Model):
    __tablename__ = 'comments'
    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey('posts.id'), nullable=False)
    author_name = db.Column(db.String(80), default='زائر')
    author_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class SiteSettings(db.Model):
    __tablename__ = 'site_settings'
    id = db.Column(db.Integer, primary_key=True)
    site_name = db.Column(db.String(200), default='مقهى منجم بوخضرة')
    color_theme = db.Column(db.String(20), default='blue')    # blue / orange
    cover_url = db.Column(db.String(500), default='')
    cover_type = db.Column(db.String(10), default='image')    # image / video
    logo_url = db.Column(db.String(500), default='')
    icon_style = db.Column(db.String(20), default='default')  # default / minimal / colorful

    @staticmethod
    def get():
        s = SiteSettings.query.first()
        if not s:
            s = SiteSettings()
            db.session.add(s)
            db.session.commit()
        return s
