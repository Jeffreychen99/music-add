import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from music_add.web_jobs import Jobs
from tests.test_web import WebHTTPTests, wait_job
from music_add.youtube import search

class SearchJobsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.jobs = Jobs(Path(self.temp.name))
    def tearDown(self):
        self.jobs.close()
        self.temp.cleanup()
    def test_search_is_metadata_only_and_filters_untrusted_ids(self):
        entries = [
            {'id':'abcdefghijk','title':'<img onerror=alert(1)>','channel':'Artist','duration':123},
            {'id':'abcdefghijk','title':'duplicate'},
            {'id':'../../bad'},
            {'id':'ABCDEFGHIJK','duration':float('nan'),'is_live':True},
        ]
        with patch('music_add.web_jobs.search', return_value=entries) as fetch, patch('music_add.web_jobs.acquire') as acquire, patch('music_add.web_jobs.source') as source, patch('music_add.web_jobs.scan_library') as scan:
            result=wait_job(self.jobs,self.jobs.search_youtube(' test song '))['result']
            fetch.assert_called_once_with('test song',limit=12)
            acquire.assert_not_called(); source.assert_not_called(); scan.assert_not_called()
        self.assertEqual(len(result['videos']),2)
        self.assertEqual(result['videos'][0]['url'],'https://www.youtube.com/watch?v=abcdefghijk')
        self.assertEqual(result['videos'][0]['title'],'<img onerror=alert(1)>')
        self.assertIsNone(result['videos'][1]['duration'])
        self.assertTrue(result['videos'][1]['live'])
    def test_search_selection_prepares_with_one_extraction(self):
        video = {"id": "abcdefghijk", "title": "Example song", "artist": "Example artist"}
        with patch("music_add.web_jobs.search", return_value=[video]) as search_fetch:
            lookup = wait_job(self.jobs, self.jobs.search_youtube("example song"))
            repeat = wait_job(self.jobs, self.jobs.search_youtube("Example  song"))
        self.assertEqual(repeat["result"]["videos"], lookup["result"]["videos"])
        search_fetch.assert_called_once()

        original = Path(self.temp.name) / "source.m4a"
        lib = {"tracks": [], "playlists": []}
        with patch.object(self.jobs, "_analyze", return_value={"scan": {"duration": 3}}), \
             patch("music_add.web_jobs.acquire_with_info", return_value=(original, video)) as acquire, \
             patch("music_add.web_jobs.retain_source", return_value=original), \
             patch("music_add.web_jobs.storage.library", return_value=lib), \
             patch("music_add.web_jobs.source") as metadata:
            prepared = wait_job(self.jobs, self.jobs.prepare(lookup["id"], video["id"]))
        self.assertEqual(prepared["result"]["source_id"], "youtube:abcdefghijk")
        self.assertEqual(prepared["result"]["tags"]["artist"], "Example artist")
        acquire.assert_called_once()
        metadata.assert_not_called()

    def test_empty_and_invalid_query(self):
        for query in ['', ' '*4, 'x'*301]:
            with self.assertRaises(ValueError): self.jobs.search_youtube(query)
        with patch('music_add.web_jobs.search',return_value=[]):
            self.assertEqual(wait_job(self.jobs,self.jobs.search_youtube('nothing'))['result']['videos'],[])
    def test_failed_search_is_retryable(self):
        with patch('music_add.web_jobs.search',side_effect=RuntimeError('YouTube unavailable')):
            job=self.jobs.search_youtube('song')
            self.jobs.executor.shutdown(wait=True)
            self.assertEqual(self.jobs.snapshot(job['id'])['state'],'error')
    def test_extractor_uses_flat_metadata_and_separate_argument(self):
        with patch('music_add.youtube.ytdlp',return_value='{"entries": []}') as extract:
            self.assertEqual(search('--song',limit=12),[])
        extract.assert_called_once_with('--flat-playlist','--dump-single-json','--','ytsearch12:--song')

class SearchHTTPTests(WebHTTPTests):
    def test_search_route_requires_auth_and_returns_search_job(self):
        body=json.dumps({'query':'song','mode':'youtube'})
        self.assertEqual(self.request('POST','/api/lookup',body)[0],403)
        with patch('music_add.web_jobs.search',return_value=[]):
            code,_,data=self.request('POST','/api/lookup',body,{'X-Music-Token':self.server.token})
            self.assertEqual(code,202)
            job=wait_job(self.jobs,json.loads(data))
            self.assertEqual(job['kind'],'youtube_search')
        code,_,_=self.request('POST','/api/lookup','{"query":"song","mode":"bad"}',{'X-Music-Token':self.server.token})
        self.assertEqual(code,400)
