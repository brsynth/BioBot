"""Returning to the login page must retain an already authenticated session."""
import ast
from pathlib import Path
import types
import unittest
from unittest.mock import Mock


class LoginNavigationTests(unittest.TestCase):
    def route(self, user=None, target=''):
        tree = ast.parse((Path(__file__).resolve().parents[1]/'biobot/app.py').read_text())
        route = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'login')
        route.decorator_list = []
        session = {'user':user, 'encryption_key':'keep-key', 'answer_session':'keep-session'} if user else {}
        namespace = dict(request=types.SimpleNamespace(method='GET', args={'next':target}),session=session,
                         redirect=lambda url:url,render_template=lambda name:name,get_db_connection=Mock())
        exec(compile(ast.Module(body=[route], type_ignores=[]), '<login-route>', 'exec'), namespace)
        result = namespace['login']()
        namespace['get_db_connection'].assert_not_called()
        return result, session

    def test_authenticated_back_navigation_returns_to_app_without_replacing_session(self):
        result, session = self.route(1)
        self.assertEqual(result, '/')
        self.assertEqual(session, {'user':1, 'encryption_key':'keep-key', 'answer_session':'keep-session'})

    def test_authenticated_navigation_accepts_only_local_redirect_targets(self):
        self.assertEqual(self.route(1, '/survey')[0], '/survey')
        self.assertEqual(self.route(1, '//elsewhere.example')[0], '/')

    def test_signed_out_users_still_get_login_form(self):
        self.assertEqual(self.route()[0], 'login.html')
