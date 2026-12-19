"""GUI 和命令行共用的单篇采集流程。"""
from contextlib import closing

from .cleaner import clean_csdn_html
from .image_helper import ImageBatch


def collect_one(downloader, store, folder, item, settings, log, *, kb=None):
    downloader.check_stop()
    if not settings.overwrite and (store.exists(folder, item.article_id) or
                                   (kb is not None and kb.contains(item.article_id))):
        return None
    directory = store.folder_path(folder, item.article_id)
    html = downloader.get_text(item.url)
    if kb is not None and settings.simhash_enabled and not settings.overwrite:
        checked = clean_csdn_html(html, item.url, item)
        kb.check_duplicate(item.article_id, checked.markdown_body, settings.simhash_threshold)
    with closing(ImageBatch(downloader, directory, item, settings, log)) as batch:
        post = clean_csdn_html(html, item.url, item, prepare_images=batch.prepare)
        with batch.publish():
            path = store.save(folder, post)
        if kb is not None:
            kb.add_file(path)
        return post, path
