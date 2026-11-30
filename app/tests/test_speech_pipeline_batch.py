import math,shutil,struct,tempfile,unittest,wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from videostudio.providers import Pipeline

class Worker:
    batch_size=4
    calls=[]
    sizes=[]
    def __init__(self,*args):self.sizes.append(args[4] if len(args)>4 else None)
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def write_line(self,*args):raise AssertionError('expected batched generation')
    def write_lines(self,texts,outputs,on_complete):
        self.calls.append(list(texts))
        for index,path in enumerate(outputs):
            with wave.open(str(path),'wb') as output:
                output.setparams((1,2,48000,0,'NONE','not compressed'))
                output.writeframes(b''.join(struct.pack('<h',int(3000*math.sin(2*math.pi*440*i/48000))) for i in range(24000)))
            on_complete(index)

@unittest.skipUnless(shutil.which('ffmpeg'),'FFmpeg required')
class SpeechPipelineBatchTests(unittest.TestCase):
    def test_batch_keeps_utterance_boundaries_and_retry_generates_only_missing_line(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);Worker.calls=[];Worker.sizes=[]
            voices=SimpleNamespace(root=root,selected=lambda _:dict(id='voice',kind='preset'))
            pipeline=Pipeline(voices)
            job={'id':'job','output':str(root),'request':{'voice_id':'voice','speech_batch_size':33},'checkpoints':{'script':{'scenes':[
                {'scene_id':'s1','narration_lines':['Câu thứ nhất.','Câu thứ hai.']},
                {'scene_id':'s2','narration':'Câu thứ ba.'}]}}}
            with patch('videostudio.providers.SpeechJob',Worker):
                first=pipeline._speech_attempt(job,lambda:None,root)
                self.assertEqual(Worker.sizes,[33])
                self.assertEqual(Worker.calls,[['Câu thứ nhất.','Câu thứ hai.','Câu thứ ba.']])
                self.assertEqual([u['narration'] for u in first['utterances']],Worker.calls[0])
                self.assertEqual([u['scene_id'] for u in first['utterances']],['s1','s1','s2'])
                self.assertEqual([u['start'] for u in first['utterances']],[0,.5,1.])
                original=(root/'speech-0000.wav').read_bytes()
                (root/'speech-0001.wav').unlink()
                job['request']['speech_batch_size']=512
                second=pipeline._speech_attempt(job,lambda:None,root)
                self.assertEqual(Worker.calls[-1],['Câu thứ hai.'])
                self.assertEqual(Worker.sizes,[33,512])
                self.assertEqual((root/'speech-0000.wav').read_bytes(),original)
                self.assertEqual(len(second['utterances']),3)

    def test_a_long_sentence_split_for_captions_is_spoken_whole(self):
        # Viking video, 2026-11-30: the caption pieces of one sentence were read one by one, pausing mid-phrase.
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);Worker.calls=[];Worker.sizes=[]
            pipeline=Pipeline(SimpleNamespace(root=root,selected=lambda _:dict(id='voice',kind='preset')))
            pieces=['Đứng trấn ngay nút cổ chai ấy,','gã Na Uy vung cây rìu cán dài hai tay bổ đôi cả',
                    'khiên gỗ lẫn mũ sắt bất kỳ ai bước qua lằn ranh.','Hết tốp này tới tốp khác gục xuống.']
            job={'id':'job','output':str(root),'request':{'voice_id':'voice'},'checkpoints':{'script':{'scenes':[
                {'scene_id':'s1','narration_lines':pieces},{'scene_id':'s2','narration_lines':['Cảnh sau chưa hết câu']}]}}}
            with patch('videostudio.providers.SpeechJob',Worker):
                speech=pipeline._speech_attempt(job,lambda:None,root)
            self.assertEqual(Worker.calls,[[' '.join(pieces[:3]),pieces[3],'Cảnh sau chưa hết câu']])
            utterances=speech['utterances']
            self.assertEqual([u['narration'] for u in utterances],pieces+['Cảnh sau chưa hết câu'])   # captions keep their pieces
            self.assertEqual([u['speech_unit'] for u in utterances],[0,0,0,1,2])
            first=utterances[:3]
            self.assertAlmostEqual(first[0]['start'],0);self.assertAlmostEqual(first[-1]['end'],.5)
            words=[len(p.split()) for p in pieces[:3]]
            for utterance,count in zip(first,words):
                self.assertAlmostEqual(utterance['duration'],.5*count/sum(words))
            self.assertEqual([u['start'] for u in speech['scenes']],[0,1.])
            listing=(root/'speech-concat.txt').read_text().splitlines()
            self.assertEqual(len(listing),3)                                                             # each sound file once

    def test_speech_units_join_pieces_until_a_sentence_ends(self):
        from videostudio.providers import speech_units
        units=speech_units([{'narration_lines':['Một câu ngắn.','Câu dài bị chia,','ở đây (có bản chép là','chậu gỗ) thả trôi.']},
                            {'narration':'Lời đọc “trong ngoặc.”'}])
        self.assertEqual([u['text'] for u in units],['Một câu ngắn.','Câu dài bị chia, ở đây (có bản chép là chậu gỗ) thả trôi.','Lời đọc “trong ngoặc.”'])
        self.assertEqual([[i for i,_ in u['lines']] for u in units],[[0],[1,2,3],[0]])
        heading=speech_units([{'narration_lines':['Trương Phi của Na Uy','Tại sao lại gọi thế?','Khi lính Viking còn','đang ngơ ngác, mọi chuyện đã muộn.']}])
        self.assertEqual([u['text'] for u in heading],['Trương Phi của Na Uy','Tại sao lại gọi thế?','Khi lính Viking còn đang ngơ ngác, mọi chuyện đã muộn.'])
