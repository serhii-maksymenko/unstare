import Cairo from 'gi://cairo';
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const IFACE_XML = `
<node>
  <interface name="org.unstare.Overlay">
    <method name="Ping">
      <arg type="s" direction="out" name="reply"/>
    </method>
    <method name="IsFullscreenActive">
      <arg type="b" direction="out" name="fullscreen"/>
    </method>
    <method name="Show">
      <arg type="s" direction="in" name="kind"/>
      <arg type="s" direction="in" name="position"/>
      <arg type="s" direction="in" name="monitor"/>
      <arg type="i" direction="in" name="sizePx"/>
      <arg type="i" direction="in" name="marginPx"/>
      <arg type="d" direction="in" name="opacity"/>
      <arg type="d" direction="in" name="intensity"/>
      <arg type="b" direction="in" name="clickThrough"/>
      <arg type="s" direction="in" name="message"/>
      <arg type="i" direction="in" name="remainingSec"/>
      <arg type="i" direction="in" name="totalSec"/>
    </method>
    <method name="PreviewOnce">
      <arg type="s" direction="in" name="kind"/>
      <arg type="s" direction="in" name="position"/>
      <arg type="s" direction="in" name="monitor"/>
      <arg type="i" direction="in" name="sizePx"/>
      <arg type="i" direction="in" name="marginPx"/>
      <arg type="d" direction="in" name="opacity"/>
      <arg type="i" direction="in" name="breakSec"/>
    </method>
    <method name="ConfirmBlink"/>
    <method name="Hide"/>
  </interface>
</node>
`;

function blinkCurve(phaseSec) {
    const t = phaseSec % 2.2;
    if (t < 0.45) return 1.0;
    if (t < 0.70) return 0.5 * (1.0 + Math.cos(Math.PI * ((t - 0.45) / 0.25)));
    if (t < 0.85) return 0.0;
    if (t < 1.20) return 0.5 * (1.0 - Math.cos(Math.PI * ((t - 0.85) / 0.35)));
    return 1.0;
}

export default class UnstareOverlayExtension extends Extension {
    enable() {
        this._state = {
            visible: false,
            confirmUntilUs: 0,
            startUs: 0,
            kind: 'blink',
            position: 'top_right',
            monitor: 'active',
            sizePx: 96,
            marginPx: 32,
            opacity: 0.85,
            intensity: 1.0,
            clickThrough: true,
            message: 'Blink',
            remainingSec: 0,
            totalSec: 0,
        };
        this._animId = 0;
        this._previewHideId = 0;
        this._actor = new St.DrawingArea({reactive: false, visible: false});
        this._actor.connect('repaint', area => this._repaint(area));
        this._actor.connect('button-press-event', () => {
            if (!this._state.clickThrough) {
                this.Hide();
            }
        });
        Main.layoutManager.uiGroup.add_child(this._actor);

        this._dbus = Gio.DBusExportedObject.wrapJSObject(IFACE_XML, this);
        this._dbus.export(Gio.DBus.session, '/org/unstare/Overlay');
    }

    disable() {
        this._stopTimers();
        if (this._dbus) {
            this._dbus.unexport();
            this._dbus = null;
        }
        if (this._actor) {
            Main.layoutManager.uiGroup.remove_child(this._actor);
            this._actor.destroy();
            this._actor = null;
        }
    }

    Ping() {
        return 'pong';
    }

    IsFullscreenActive() {
        const win = global.display.get_focus_window();
        return Boolean(win && win.is_fullscreen());
    }

    Show(kind, position, monitor, sizePx, marginPx, opacity, intensity, clickThrough, message, remainingSec = 0, totalSec = 0) {
        this._clearPreviewTimer();
        const wasHidden = !this._state.visible;
        Object.assign(this._state, {
            visible: true,
            confirmUntilUs: 0,
            kind,
            position,
            monitor,
            sizePx: Math.max(48, sizePx),
            marginPx: Math.max(0, marginPx),
            opacity,
            intensity,
            clickThrough,
            message,
            remainingSec,
            totalSec,
        });
        if (wasHidden) {
            this._state.startUs = GLib.get_monotonic_time();
        }
        this._placeActor();
        this._actor.reactive = !clickThrough;
        this._actor.visible = true;
        this._ensureAnimTimer();
        this._actor.queue_repaint();
    }

    PreviewOnce(kind, position, monitor, sizePx, marginPx, opacity, breakSec = 20) {
        const isBreak = kind === 'break_20_20_20';
        this.Show(
            kind,
            position,
            monitor,
            sizePx,
            marginPx,
            opacity,
            1.0,
            false,
            isBreak ? 'Look 20 ft away' : 'Blink preview',
            isBreak ? breakSec : 0,
            isBreak ? breakSec : 0,
        );
        this._previewHideId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 5000, () => {
            this._previewHideId = 0;
            this.Hide();
            return GLib.SOURCE_REMOVE;
        });
    }

    ConfirmBlink() {
        if (!this._state.visible) return;
        this._state.confirmUntilUs = GLib.get_monotonic_time() + 750000;
        this._state.clickThrough = true;
        this._state.message = 'Nice blink!';
        this._actor.reactive = false;
        this._ensureAnimTimer();
        this._actor.queue_repaint();
    }

    Hide() {
        this._stopTimers();
        this._state.visible = false;
        this._state.confirmUntilUs = 0;
        if (this._actor) {
            this._actor.visible = false;
        }
    }

    _clearPreviewTimer() {
        if (this._previewHideId) {
            GLib.source_remove(this._previewHideId);
            this._previewHideId = 0;
        }
    }

    _stopTimers() {
        this._clearPreviewTimer();
        if (this._animId) {
            GLib.source_remove(this._animId);
            this._animId = 0;
        }
    }

    _ensureAnimTimer() {
        if (this._animId) return;
        this._animId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 33, () => {
            const nowUs = GLib.get_monotonic_time();
            if (this._state.confirmUntilUs > 0 && nowUs >= this._state.confirmUntilUs) {
                this.Hide();
                return GLib.SOURCE_REMOVE;
            }
            if (!this._state.visible) {
                this._animId = 0;
                return GLib.SOURCE_REMOVE;
            }
            this._actor.queue_repaint();
            return GLib.SOURCE_CONTINUE;
        });
    }

    _pickMonitor() {
        const monitors = Main.layoutManager.monitors;
        if (!monitors || monitors.length === 0) return Main.layoutManager.primaryMonitor;
        if (this._state.monitor === 'primary') return Main.layoutManager.primaryMonitor;
        if (this._state.monitor === 'secondary') {
            return monitors.find(m => m !== Main.layoutManager.primaryMonitor) || monitors[0];
        }
        return Main.layoutManager.currentMonitor || Main.layoutManager.primaryMonitor;
    }

    _placeActor() {
        const mon = this._pickMonitor();
        const isBreak = this._state.kind === 'break_20_20_20';
        const fontSize = Math.max(11, Math.round(this._state.sizePx * 0.13));
        const textEstW = Math.round((this._state.message || 'Blink').length * fontSize * 0.62) + 48;
        const baseW = isBreak
            ? Math.max(210, Math.round(this._state.sizePx * 2.35))
            : Math.max(140, Math.round(this._state.sizePx * 1.9));
        const w = Math.min(420, Math.max(baseW, textEstW));
        const h = isBreak
            ? Math.max(142, Math.round(this._state.sizePx * 1.62))
            : Math.max(108, Math.round(this._state.sizePx * 1.38));
        const m = this._state.marginPx;
        const pos = this._state.position;

        let x = mon.x + Math.round((mon.width - w) / 2);
        if (pos.endsWith('left')) x = mon.x + m;
        else if (pos.endsWith('right')) x = mon.x + mon.width - w - m;

        let y = mon.y + Math.round((mon.height - h) / 2);
        if (pos.startsWith('top')) y = mon.y + m;
        else if (pos.startsWith('bottom')) y = mon.y + mon.height - h - m;

        this._actor.set_size(w, h);
        this._actor.set_position(x, y);
    }

    _repaint(area) {
        const cr = area.get_context();
        const [w, h] = area.get_surface_size();
        const nowUs = GLib.get_monotonic_time();
        const elapsed = Math.max(0, (nowUs - this._state.startUs) / 1e6);
        const isConfirm = this._state.confirmUntilUs > 0;
        const fade = isConfirm
            ? Math.min(1.0, Math.max(0.0, (this._state.confirmUntilUs - nowUs) / 350000))
            : Math.min(1.0, elapsed / 0.22);
        const alpha = this._state.opacity * this._state.intensity * fade;

        // Rounded translucent card
        const pad = 6;
        const rw = w - pad * 2;
        const rh = h - pad * 2;
        const r = Math.min(20, rh * 0.25);

        cr.newSubPath();
        cr.arc(pad + rw - r, pad + r, r, -Math.PI / 2, 0);
        cr.arc(pad + rw - r, pad + rh - r, r, 0, Math.PI / 2);
        cr.arc(pad + r, pad + rh - r, r, Math.PI / 2, Math.PI);
        cr.arc(pad + r, pad + r, r, Math.PI, 3 * Math.PI / 2);
        cr.closePath();

        cr.setSourceRGBA(20 / 255, 26 / 255, 36 / 255, 0.88 * alpha);
        cr.fillPreserve();

        const [ar, ag, ab] = isConfirm
            ? [52 / 255, 211 / 255, 153 / 255]
            : this._state.kind === 'break_20_20_20'
                ? [245 / 255, 158 / 255, 11 / 255]
                : [56 / 255, 189 / 255, 248 / 255];
        cr.setSourceRGBA(ar, ag, ab, (this._state.kind === 'break_20_20_20' ? 0.75 : 0.65) * alpha);
        cr.setLineWidth(this._state.kind === 'break_20_20_20' ? 2.0 : 1.8);
        cr.stroke();

        const cx = w / 2;
        if (this._state.kind === 'break_20_20_20') {
            // Distinct warm-amber 20-20-20 break card (no blinking eye)
            cr.setSourceRGBA(0.92, 0.94, 0.97, alpha);
            cr.selectFontFace('Sans', Cairo.FontSlant.NORMAL, Cairo.FontWeight.BOLD);
            cr.setFontSize(Math.max(13, Math.round(this._state.sizePx * 0.15)));
            const title = this._state.message || 'Look 20 ft away';
            const tExt = cr.textExtents(title);
            cr.moveTo(cx - tExt.width / 2, pad + rh * 0.25);
            cr.showText(title);

            cr.setSourceRGBA(251 / 255, 191 / 255, 36 / 255, alpha);
            cr.setFontSize(Math.max(30, Math.round(this._state.sizePx * 0.42)));
            const countText = `${this._state.remainingSec}s`;
            const cExt = cr.textExtents(countText);
            cr.moveTo(cx - cExt.width / 2, pad + rh * 0.63);
            cr.showText(countText);

            // Progress bar
            const total = Math.max(1, this._state.totalSec || this._state.remainingSec);
            const frac = Math.max(0, Math.min(1, this._state.remainingSec / total));
            const barW = rw - 40;
            const barH = 6;
            const barX = pad + 20;
            const barY = pad + rh * 0.74;
            cr.setSourceRGBA(1, 1, 1, 0.15 * alpha);
            cr.rectangle(barX, barY, barW, barH);
            cr.fill();
            if (frac > 0) {
                cr.setSourceRGBA(ar, ag, ab, alpha);
                cr.rectangle(barX, barY, Math.max(barH, barW * frac), barH);
                cr.fill();
            }

            cr.setSourceRGBA(0.85, 0.89, 0.94, 0.65 * alpha);
            cr.selectFontFace('Sans', Cairo.FontSlant.NORMAL, Cairo.FontWeight.NORMAL);
            cr.setFontSize(Math.max(10, Math.round(this._state.sizePx * 0.11)));
            const hint = this._state.clickThrough ? 'Rest your eyes' : 'Click to skip';
            const hExt = cr.textExtents(hint);
            cr.moveTo(cx - hExt.width / 2, pad + rh * 0.92);
            cr.showText(hint);
            cr.$dispose();
            return;
        }

        // Animated Bezier eye
        const cy = pad + rh * 0.44;
        const rx = Math.min(rw * 0.34, this._state.sizePx * 0.56);
        const ryMax = rx * 0.56;
        const openness = isConfirm
            ? 0.12
            : this._state.kind === 'break_20_20_20'
                ? 0.55 + 0.15 * Math.sin(elapsed * 2.0)
                : blinkCurve(elapsed);
        const ry = ryMax * openness;

        cr.save();
        cr.moveTo(cx - rx, cy);
        cr.curveTo(cx - rx * 0.45, cy - ry * 1.35, cx + rx * 0.45, cy - ry * 1.35, cx + rx, cy);
        cr.curveTo(cx + rx * 0.45, cy + ry * 1.35, cx - rx * 0.45, cy + ry * 1.35, cx - rx, cy);

        if (openness > 0.06) {
            cr.save();
            cr.clipPreserve();
            cr.setSourceRGBA(0.94, 0.96, 0.98, alpha);
            cr.fill();
            const irisR = ryMax * 0.72;
            cr.arc(cx, cy, irisR, 0, Math.PI * 2);
            cr.setSourceRGBA(ar, ag, ab, alpha);
            cr.fill();
            cr.arc(cx, cy, irisR * 0.44, 0, Math.PI * 2);
            cr.setSourceRGBA(0.06, 0.09, 0.13, alpha);
            cr.fill();
            cr.restore();
        }
        cr.setSourceRGBA(isConfirm ? ar : 0.9, isConfirm ? ag : 0.93, isConfirm ? ab : 0.97, alpha);
        cr.setLineWidth(2.4);
        cr.setLineCap(Cairo.LineCap.ROUND);
        cr.stroke();
        cr.restore();

        // Caption
        cr.setSourceRGBA(0.9, 0.93, 0.97, alpha);
        cr.selectFontFace('Sans', Cairo.FontSlant.NORMAL, Cairo.FontWeight.NORMAL);
        cr.setFontSize(Math.max(11, Math.round(this._state.sizePx * 0.13)));
        const text = this._state.message || 'Blink';
        const ext = cr.textExtents(text);
        cr.moveTo(cx - ext.width / 2, pad + rh * 0.86);
        cr.showText(text);
        cr.$dispose();
    }
}
