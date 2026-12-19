"""GUI 和命令行共用的单篇采集流程。"""
from contextlib import closing

from .cleaner import clean_csdn_html
from .image_helper import ImageBatch


def collect_one(downloader, store, folder, item, settings, log):
    downloader.check_stop()
    if not settings.overwrite and store.exists(folder, item.article_id):
        return None
    directory = store.folder_path(folder, item.article_id)
    html = downloader.get_text(item.url)
    with closing(ImageBatch(downloader, directory, item, settings, log)) as batch:
        post = clean_csdn_html(html, item.url, item, prepare_images=batch.prepare)
        with batch.publish():
            path = store.save(folder, post)
        return post, path
