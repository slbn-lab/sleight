"""Stereo contracts at the renderer, live protocol and preset boundaries."""

from dataclasses import replace
from unittest import TestCase

import numpy as np

from sleight.live_worker import LiveChain, scene_takes
from sleight.library import ARTISTS, EFFECTS
from sleight.preset import STEREO, Preset
from sleight.protocol import command_from
from sleight.scene import Scene
from sleight.worker import RATE


class StereoTests(TestCase):
    def setUp(self):
        self.p = Preset(binaural=False, matrix=STEREO, breadth=0, room=0)
        self.x = np.random.default_rng(17).normal(0,.06,(2,16000)).astype("f4")

    def render(self, matrix=STEREO, **kw):
        return Scene(RATE, replace(self.p,matrix=matrix,**kw).scene_controls()).process(self.x)

    def test_neutral_fold_and_difference_controls(self):
        np.testing.assert_allclose(self.render(),self.x,atol=3e-8)
        mono = self.x.mean(axis=0)
        np.testing.assert_allclose(self.render((0,*STEREO[1:])),[mono,mono],atol=3e-8)
        side = (self.x[0]-self.x[1])*.5
        got = self.render((1,-6,3,0,0,1,1,1))
        np.testing.assert_allclose(got[0],mono*10**(-6/20)+side*10**(3/20),atol=5e-8)

    def test_room_does_not_spend_breadth_and_width_preserves_fold(self):
        self.x[1] = self.x[0]
        for walls in [(),(5,)]:
            base = self.render(room=1,walls=walls)
            self.assertGreater(np.std(base-self.x),.001)
            wide = self.render((1.8,0,-4,0,130,.6,1.2,1.7),breadth=.8,room=1,walls=walls)
            np.testing.assert_allclose(wide.mean(axis=0),base.mean(axis=0),atol=6e-8)
            self.assertGreater(np.std(wide-base),.001)

    def test_pan_transfers_balance_only_attenuates(self):
        self.x[1] = 0
        pan = self.render(position=1)
        np.testing.assert_allclose(pan[0],0,atol=1e-7)
        np.testing.assert_allclose(pan[1],self.x[0]/np.sqrt(2),atol=2e-8)
        np.testing.assert_allclose(self.render((1,0,0,1,0,1,1,1)),0)

    def test_band_weights_and_bass_focus_after_pan(self):
        for i,hz in enumerate((30,710,12500)):
            tone = np.sin(2*np.pi*hz*np.arange(16000)/RATE).astype("f4")
            self.x[:] = [tone,-tone]
            matrix = list(STEREO)
            matrix[5+i] = 0
            muted = self.render(tuple(matrix))
            self.assertLess(np.std(muted[:,5000:]),.31)
            self.x[1] = tone
            y = self.render((1,0,0,0,180,1,1,1),position=.85)
            ratio = np.std((y[0]-y[1])[5000:])/np.std(tone)
            if i == 0:
                self.assertLess(ratio,.05)
            else:
                self.assertGreater(ratio,1.)

    def test_streaming_and_width_reversal(self):
        p = replace(self.p, walls=(7,),room=.7,breadth=.4,matrix=(1.12, 0., -.3, 0., 100, .85, 1., 1.22))
        s = Scene(RATE,p.scene_controls())
        blocks = [s.process(self.x[:,i:i+379]) for i in range(0,self.x.shape[1],379)]
        expected = Scene(RATE,p.scene_controls()).process(self.x)
        np.testing.assert_allclose(np.concatenate(blocks,axis=1),expected,atol=3e-7)
        image = s.image
        for width in (2,0,1.3):
            s.configure(replace(p,matrix=(width,*p.matrix[1:])).scene_controls())
            s.process(self.x[:,:128])
            self.assertIs(s.image,image)
        s.process(self.x)
        self.assertAlmostEqual(image.matrix.width,1.3)

    def test_all_effects_survive_live_and_preset_round_trips(self):
        live = LiveChain(Preset.listening())
        for scene in (*EFFECTS.values(), *ARTISTS.values()):
            p = replace(scene, binaural=False, placement_amount=None)
            for q in (p, replace(p,walls=()), replace(p,softness=0), replace(p,softness=0,walls=()),
                      scene, replace(scene,placement_amount=0.), replace(scene,placement_amount=.5)):
                self.assertEqual(Preset.read(q.document()),q)
                packet = q.scene_controls()
                self.assertTrue(scene_takes(packet))
                live.handle(command_from({"scene":list(packet)}))
                self.assertEqual(live.scene.controls,packet)
                out = live.process(self.x[:,:512]*10)
                self.assertTrue(np.isfinite(out).all())
                self.assertLessEqual(np.max(abs(out)),1.)

    def test_reject_malformed_controls_and_keep_old_pins(self):
        old = replace(self.p,matrix=())
        self.assertEqual(Preset.read(old.document()).scene_controls(),(0,0,0,0))
        for matrix in [(),(True,*STEREO[1:]),(3,*STEREO[1:]),(1,0,0,0,8,1,1,1),(1,0,0,0,0,1,1,np.nan)]:
            with self.assertRaises(ValueError):
                Preset.read(dict(self.p.document(),matrix=list(matrix)))
            self.assertFalse(scene_takes((-5,*matrix,*self.p.scene_controls()[9:])))
