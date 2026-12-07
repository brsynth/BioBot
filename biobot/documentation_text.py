"""Clean downloaded and legacy documentation before display or indexing."""
import re

TEXT_VERSION = 1


class DocumentationUnavailable(ValueError):
    """Expected outcome when a device has no usable local documentation to index."""


def repair_encoding(text):
    # Repair UTF-8 bytes previously decoded as Western text, without changing
    # valid Unicode or requiring the entire document to share one encoding.
    def repair(match):
        value = match.group()
        for _ in range(2):
            previous = value
            for encoding in ('cp1252', 'latin1'):
                try:
                    value = value.encode(encoding).decode('utf-8')
                    break
                except (UnicodeEncodeError, UnicodeDecodeError):
                    continue
            if value == previous:
                break
        return value
    return re.sub(r'[^\x00-\x7f]+', repair, text)


def is_html(text):
    return bool(re.match(r'\s*(?:<!doctype\s+html|<html\b|<head\b|<body\b)', text, re.I))


def html_document(soup):
    # GitHub's file viewer wraps the real document in navigation and metadata.
    return (soup.select_one('article.markdown-body, .markdown-body') or soup.find('article')
            or soup.find('main') or soup.find('div', role='main')
            or soup.find('div', class_=re.compile(r'content|document|body', re.I)) or soup.body or soup)


def clean_document_text(text):
    text = repair_encoding(text)
    if is_html(text):
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(text, 'html.parser')
        for tag in soup(['script', 'style', 'nav', 'footer', 'header', 'aside']):
            tag.decompose()
        text = html_document(soup).get_text(separator='\n', strip=True)
    return re.sub(r'\n{3,}', '\n\n', text)
