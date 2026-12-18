"""OpenFlowFrames - CustomTkinter GUI for RIFE video frame interpolation.

Thai/English interface, macOS-inspired look (sidebar + grouped cards, light/dark),
animations, live preview with before/after compare, source scrubbing, in-app playback
of the result, drag & drop, a simple batch queue, presets and remembered settings.
"""

import json
import math
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

try:
    from PIL import Image, ImageDraw, ImageTk
except ImportError:  # previews are optional
    Image = ImageDraw = ImageTk = None

try:  # drag & drop is optional too
    from tkinterdnd2 import TkinterDnD, DND_FILES
    _DnDMixin = TkinterDnD.DnDWrapper
except Exception:
    TkinterDnD = DND_FILES = None
    _DnDMixin = object

from . import engine

FACTORS = [2, 3, 4, 8]
QUALITY_CRF = [12, 17, 22, 27]
# preset -> (factor, quality index, output mode); index 0 = custom
PRESETS = [None, (2, 1, "mp4"), (4, 1, "mp4"), (8, 3, "mp4"), (2, 1, "png")]

# Bold Thai text is drawn wrongly by Tk with some Noto Sans Thai Bold files (vowels and tone
# marks go missing), so Thai text uses the regular weight. Set True to try bold again.
THAI_BOLD = False

# ---------- macOS-style palette: (light, dark) ----------
WINDOW_BG = ("#F5F5F7", "#1E1E1E")
SIDEBAR_BG = ("#E8E8ED", "#262628")
SIDEBAR_CARD = ("#FFFFFF", "#333335")
CARD = ("#FFFFFF", "#2C2C2E")
FIELD = ("#F2F2F7", "#434346")
HAIRLINE = ("#D1D1D6", "#48484A")
TEXT = ("#1D1D1F", "#F5F5F7")
TEXT2 = ("#6E6E73", "#98989D")
TEXT_DISABLED = ("#AEAEB2", "#636366")
ACCENT = ("#007AFF", "#0A84FF")
ACCENT_HOVER = ("#0062CC", "#409CFF")
SECONDARY = ("#E5E5EA", "#434346")
SECONDARY_HOVER = ("#D1D1D6", "#545458")
SEGMENT_ON = ("#FFFFFF", "#6C6C70")
DANGER = ("#FF3B30", "#FF453A")
SUCCESS = ("#34C759", "#30D158")
SCREEN = ("#1C1C1E", "#000000")
ON_SCREEN = "#AEAEB2"

# ---------- strings: key -> (Thai, English) ----------
T = {
    "app_sub": ("ทำวิดีโอให้ลื่นขึ้นด้วย AI", "Make video smoother with AI"),
    "sec_source": ("ต้นฉบับ", "Source"),
    "sec_dest": ("ปลายทาง", "Destination"),
    "sec_convert": ("การแปลง", "Conversion"),
    "path_ph": ("เลือกวิดีโอหรือโฟลเดอร์ภาพ…", "Choose a video or image folder…"),
    "btn_video": ("เลือกวิดีโอ…", "Choose Video…"),
    "btn_folder": ("เลือกโฟลเดอร์ภาพ…", "Choose Image Folder…"),
    "out_ph": ("ไม่ระบุ = บันทึกไว้ข้างไฟล์ต้นฉบับ", "Empty = save next to the source"),
    "btn_choose": ("เลือก…", "Choose…"),
    "row_preset": ("พรีเซ็ต", "Preset"),
    "row_model": ("โมเดล AI", "AI model"),
    "row_format": ("ส่งออกเป็น", "Export as"),
    "row_fps": ("FPS ต้นฉบับ", "Source FPS"),
    "lbl_factor": ("เพิ่มจำนวนเฟรม", "Frame multiplier"),
    "lbl_quality": ("คุณภาพวิดีโอ", "Video quality"),
    "btn_run": ("แปลงเลย", "Convert"),
    "btn_cancel": ("ยกเลิก", "Cancel"),
    "btn_reveal": ("แสดงในโฟลเดอร์", "Show in Folder"),
    "btn_prefs": ("การตั้งค่า…", "Settings…"),
    "preset0": ("กำหนดเอง", "Custom"),
    "preset1": ("ลื่นขึ้น ×2 · ใช้ทั่วไป", "Smoother ×2 · everyday"),
    "preset2": ("สโลว์โมชัน ×4", "Slow motion ×4"),
    "preset3": ("สโลว์โมชันสุดๆ ×8 · ประหยัดไฟล์", "Extreme slow-mo ×8 · small files"),
    "preset4": ("ส่งออกเฟรม PNG ×2 · ไว้ตัดต่อต่อ", "Export PNG frames ×2 · for editing"),
    "fh2": ("แทรก 1 เฟรมระหว่างทุกเฟรม ภาพลื่นขึ้นเท่าตัว", "Adds 1 frame between every pair: twice as smooth"),
    "fh3": ("แทรก 2 เฟรมระหว่างทุกเฟรม ภาพลื่นมาก", "Adds 2 frames between every pair: very smooth"),
    "fh4": ("แทรก 3 เฟรมระหว่างทุกเฟรม เหมาะกับสโลว์โมชัน", "Adds 3 frames between every pair: great for slow motion"),
    "fh8": ("แทรก 7 เฟรมระหว่างทุกเฟรม ใช้เวลานานและกินพื้นที่ดิสก์มาก", "Adds 7 frames between every pair: slow and uses lots of disk space"),
    "ex2": ("เช่น 30 → 60 fps", "e.g. 30 → 60 fps"),
    "ex3": ("เช่น 24 → 72 fps", "e.g. 24 → 72 fps"),
    "ex4": ("เช่น 30 → 120 fps", "e.g. 30 → 120 fps"),
    "ex8": ("เช่น 30 → 240 fps", "e.g. 30 → 240 fps"),
    "same": ("ความยาวและความเร็วเท่าเดิม", "same duration and speed"),
    "q0": ("สูงสุด", "Best"), "q1": ("สูง", "High"), "q2": ("กลาง", "Medium"), "q3": ("ประหยัด", "Small"),
    "qd0": ("แทบไม่ต่างจากต้นฉบับ ไฟล์ใหญ่", "Nearly identical to the source, large file"),
    "qd1": ("คมชัด สมดุลที่สุด (แนะนำ)", "Sharp and balanced (recommended)"),
    "qd2": ("ไฟล์เล็กลง เห็นความต่างเล็กน้อย", "Smaller file, slight loss"),
    "qd3": ("ไฟล์เล็กมาก ภาพอาจหยาบลง", "Very small file, softer picture"),
    "crf_png": ("โหมด PNG ไม่บีบอัดวิดีโอ จึงไม่ใช้ตัวเลือกนี้", "PNG mode doesn't compress video, so this is unused"),
    "title_none": ("ยังไม่ได้เลือกไฟล์", "No file selected"),
    "sub_none": ("เลือกวิดีโอหรือโฟลเดอร์ภาพจากแถบด้านซ้าย  (Ctrl+O)", "Choose a video or image folder from the sidebar  (Ctrl+O)"),
    "sub_none_dnd": ("เลือกวิดีโอหรือโฟลเดอร์ภาพ หรือลากมาวางที่นี่  (Ctrl+O)", "Choose a video or image folder, or drop it here  (Ctrl+O)"),
    "preview_ph": ("ภาพตัวอย่างจะแสดงที่นี่\nเลือกไฟล์เพื่อดูเฟรมแรก แล้วดูเฟรมใหม่ที่ AI สร้างตอนแปลง",
                   "The preview appears here\nPick a file to see its first frame, then watch the new frames the AI makes"),
    "kind_video": ("วิดีโอ", "Video"),
    "kind_dir": ("โฟลเดอร์ภาพ", "Image folder"),
    "audio_yes": ("มีเสียง (คัดลอกไปด้วย)", "has audio (kept)"),
    "audio_no": ("ไม่มีเสียง", "no audio"),
    "norm_note": ("ภาพทุกเฟรมจะถูกปรับเป็นขนาดเดียวกัน (RGB 8 บิต)", "frames will be resized to one size (8-bit RGB)"),
    "queue_note": ("คิว: ไฟล์ที่ {i} จาก {n}", "Queue: file {i} of {n}"),
    "read_fail": ("อ่านไฟล์ไม่ได้: {e}", "Couldn't read the file: {e}"),
    "tile_res": ("ความละเอียด", "Resolution"),
    "tile_fps": ("เฟรมเรต  (ก่อน → หลัง)", "Frame rate  (before → after)"),
    "tile_frames": ("จำนวนเฟรม  (ก่อน → หลัง)", "Frames  (before → after)"),
    "tile_dur": ("ความยาวคลิป (เท่าเดิม)", "Duration (unchanged)"),
    "est_full": ("ประมาณการ: ไฟล์ผลลัพธ์ราว {size}  ·  ใช้เวลาราว {time}", "Estimate: output ≈ {size}  ·  takes ≈ {time}"),
    "est_size": ("ประมาณการ: ไฟล์ผลลัพธ์ราว {size}  ·  เวลา: ประเมินได้หลังแปลงครั้งแรก",
                 "Estimate: output ≈ {size}  ·  time: shown after your first conversion"),
    "stage_idle": ("พร้อมใช้งาน", "Ready"),
    "stage_prep": ("กำลังเตรียมงาน", "Preparing"),
    "scrub_lbl": ("เลื่อนดูเฟรมต้นฉบับ", "Scrub source"),
    "cmp_lbl": ("ต้นฉบับ ◀ ▶ AI สร้าง", "Original ◀ ▶ AI-made"),
    "btn_play": ("▶  เล่นผลลัพธ์", "▶  Play result"),
    "btn_stop": ("■  หยุด", "■  Stop"),
    "cap_source": ("ต้นฉบับ — เฟรมแรก", "Source — first frame"),
    "cap_scrub": ("ต้นฉบับ — ตำแหน่ง {p}%", "Source — position {p}%"),
    "cap_frame": ("{stage}  ·  เฟรมที่ {label}", "{stage}  ·  frame {label}"),
    "cap_cmp": ("{stage}  ·  เฟรมที่ {label}  ·  ซ้าย: ต้นฉบับ  ขวา: AI สร้าง",
                "{stage}  ·  frame {label}  ·  left: original  right: AI-made"),
    "cap_play": ("เล่นผลลัพธ์ (ไม่มีเสียง)", "Playing the result (no audio)"),
    "elapsed": ("ผ่านไป {e}", "{e} elapsed"),
    "elapsed_eta": ("ผ่านไป {e}  ·  เหลือประมาณ {r}", "{e} elapsed  ·  about {r} left"),
    "total_time": ("ใช้เวลาทั้งหมด {e}", "Finished in {e}"),
    "log_start": ("เริ่มงาน: {src} → {dst}  ({model}, ×{f}{q})", "Started: {src} → {dst}  ({model}, ×{f}{q})"),
    "log_need_input": ("กรุณาเลือกวิดีโอหรือโฟลเดอร์ภาพก่อน", "Please choose a video or image folder first"),
    "log_outdir": ("ไม่พบโฟลเดอร์ปลายทาง: {d}", "Destination folder not found: {d}"),
    "log_cancelling": ("กำลังยกเลิก...", "Cancelling…"),
    "log_open_fail": ("เปิดโฟลเดอร์ไม่ได้: {e}", "Couldn't open the folder: {e}"),
    "log_font": ("ไม่พบฟอนต์ Noto Sans Thai จึงใช้ {f} แทน (วางไฟล์ .ttf ไว้ที่โฟลเดอร์ assets/fonts แล้วเปิดโปรแกรมใหม่)",
                 "Noto Sans Thai not found, using {f} (put the .ttf files in assets/fonts and restart)"),
    "log_pil": ("ไม่พบ Pillow จึงแสดงภาพตัวอย่างไม่ได้ (pip install pillow)", "Pillow not found, so previews are unavailable (pip install pillow)"),
    "log_queued": ("เพิ่ม {n} ไฟล์เข้าคิว", "Added {n} file(s) to the queue"),
    "log_queue_cleared": ("ล้างคิวแล้ว", "Queue cleared"),
    "toast_done": ("แปลงเสร็จแล้ว", "Conversion finished"),
    "toast_done_msg": ("{name}  ·  ใช้เวลา {e}", "{name}  ·  took {e}"),
    "toast_err": ("เกิดข้อผิดพลาด", "Something went wrong"),
    "toast_cancel": ("ยกเลิกแล้ว", "Cancelled"),
    "toast_cancel_msg": ("หยุดการแปลงเรียบร้อย", "The conversion was stopped"),
    "toast_queued": ("เพิ่มเข้าคิวแล้ว", "Added to the queue"),
    "toast_queued_msg": ("{n} ไฟล์", "{n} file(s)"),
    "toast_queue_done": ("คิวเสร็จครบแล้ว", "Queue complete"),
    "toast_queue_done_msg": ("แปลงครบ {n} ไฟล์", "All {n} files converted"),
    "toast_need_input": ("ยังไม่ได้เลือกไฟล์", "No file selected"),
    "toast_outdir": ("ไม่พบโฟลเดอร์ปลายทาง", "Destination folder not found"),
    "toast_read_fail": ("เปิดไฟล์ไม่ได้", "Couldn't open the file"),
    "toast_preset": ("ใช้พรีเซ็ตแล้ว", "Preset applied"),
    "toast_reset": ("ล้างค่าที่จำไว้แล้ว", "Remembered settings cleared"),
    "dlg_video": ("เลือกวิดีโอ", "Choose videos"),
    "dlg_folder": ("เลือกโฟลเดอร์ภาพ (png / jpg / webp)", "Choose an image folder (png / jpg / webp)"),
    "dlg_outdir": ("เลือกโฟลเดอร์ปลายทาง", "Choose the destination folder"),
    "ft_video": ("ไฟล์วิดีโอ", "Video files"),
    "ft_all": ("ทุกไฟล์", "All files"),
    # preferences
    "prefs_title": ("การตั้งค่า", "Settings"),
    "pf_lang": ("ภาษา", "Language"),
    "pf_theme": ("รูปลักษณ์", "Appearance"),
    "theme_auto": ("อัตโนมัติ", "Auto"), "theme_light": ("สว่าง", "Light"), "theme_dark": ("มืด", "Dark"),
    "pf_gpu": ("การ์ดจอ", "GPU"),
    "gpu_auto": ("อัตโนมัติ", "Auto"),
    "gpu_n": ("การ์ดจอ {n}", "GPU {n}"),
    "gpu_cpu": ("CPU (ช้ามาก)", "CPU (very slow)"),
    "pf_open": ("เปิดโฟลเดอร์เมื่อแปลงเสร็จ", "Open the folder when finished"),
    "pf_sound": ("เล่นเสียงเมื่อเสร็จ", "Play a sound when finished"),
    "pf_flash": ("กะพริบแถบงานเมื่อเสร็จ", "Flash the taskbar when finished"),
    "pf_shutdown": ("ปิดเครื่องหลังเสร็จทั้งหมด", "Shut down when everything is done"),
    "pf_reset": ("ล้างค่าที่จำไว้", "Reset remembered settings"),
    "pf_reset_done": ("ล้างแล้ว จะมีผลเมื่อเปิดโปรแกรมใหม่", "Reset. Takes effect on the next launch"),
    "pf_close": ("เสร็จสิ้น", "Done"),
    "sd_title": ("ปิดเครื่อง", "Shut down"),
    "sd_msg": ("งานเสร็จแล้ว เครื่องจะปิดใน {s} วินาที", "All done. Shutting down in {s} s"),
    "sd_cancel": ("ยกเลิกการปิดเครื่อง", "Cancel shutdown"),
}

T.update({
    "btn_retry": ("ลองอีกครั้ง", "Retry"),
    "btn_recent": ("เปิดล่าสุด…", "Recent…"),
    "btn_history": ("ประวัติ…", "History…"),
    "recent_empty": ("ยังไม่มีไฟล์ล่าสุด", "No recent files"),
    "recent_clear": ("ล้างรายการ", "Clear List"),
    "tile_codec": ("โคเดก", "Codec"),
    "tile_size": ("ขนาดไฟล์", "File size"),
    "tile_dur": ("ความยาวคลิป", "Duration"),
    "tile_fps_in": ("FPS ต้นฉบับ", "Original FPS"),
    "tile_fps_out": ("FPS ผลลัพธ์", "Output FPS"),
    "tile_frames_in": ("เฟรมต้นฉบับ", "Original frames"),
    "tile_frames_out": ("เฟรมผลลัพธ์ (ประมาณ)", "Output frames (est.)"),
    "m_elapsed": ("เวลาที่ใช้", "Elapsed"),
    "m_eta": ("เหลือประมาณ", "Remaining (est.)"),
    "m_speed": ("ความเร็ว", "Speed"),
    "speed_fmt": ("{v} เฟรม/วินาที", "{v} frames/s"),
    "empty_title": ("ลากวิดีโอหรือโฟลเดอร์ภาพมาวางที่นี่", "Drop a video or image folder here"),
    "cf_back": ("ย้อนกลับ", "Go Back"),
    "cf_quit_title": ("ปิดโปรแกรม", "Quit"),
    "cf_quit_msg": ("กำลังแปลงอยู่ ถ้าปิดโปรแกรมตอนนี้งานจะถูกยกเลิก ต้องการปิดหรือไม่",
                    "A conversion is running. Quitting now will cancel it. Quit anyway?"),
    "cf_quit_ok": ("ปิดและยกเลิกงาน", "Quit and Cancel"),
    "cf_stop_title": ("ยกเลิกงาน", "Stop Conversion"),
    "cf_stop_msg": ("ต้องการหยุดการแปลงที่กำลังทำอยู่ใช่หรือไม่ ความคืบหน้าจะหายไป",
                    "Stop the running conversion? Progress will be lost."),
    "cf_stop_ok": ("หยุดงาน", "Stop"),
    "cf_over_title": ("มีไฟล์อยู่แล้ว", "File Already Exists"),
    "cf_over_msg": ("มี “{name}” อยู่ในปลายทางแล้ว ต้องการเขียนทับหรือไม่",
                    "“{name}” already exists in the destination. Replace it?"),
    "cf_over_ok": ("เขียนทับ", "Replace"),
    "hist_title": ("ประวัติการแปลง", "Conversion History"),
    "hist_empty": ("ยังไม่มีประวัติการแปลง", "No conversions yet"),
    "hist_clear": ("ล้างประวัติ", "Clear History"),
    "hist_clear_msg": ("ต้องการล้างประวัติการแปลงทั้งหมดใช่หรือไม่", "Clear the entire conversion history?"),
    "hist_ok": ("สำเร็จ", "Completed"),
    "hist_fail": ("ล้มเหลว", "Failed"),
    "hist_cancel": ("ยกเลิก", "Cancelled"),
    "hist_show": ("แสดง", "Show"),
    "cat_general": ("ทั่วไป", "General"),
    "cat_appearance": ("รูปลักษณ์", "Appearance"),
    "cat_output": ("ปลายทาง", "Output"),
    "cat_models": ("โมเดล AI", "AI Models"),
    "cat_gpu": ("การ์ดจอและประสิทธิภาพ", "GPU & Performance"),
    "cat_language": ("ภาษา", "Language"),
    "cat_about": ("เกี่ยวกับ", "About"),
    "pf_outdir": ("โฟลเดอร์ปลายทาง", "Destination folder"),
    "pf_outdir_none": ("ข้างไฟล์ต้นฉบับ", "Next to the source"),
    "pf_outdir_clear": ("ล้าง", "Clear"),
    "pf_clear_recent": ("ล้างไฟล์ล่าสุด", "Clear Recent Files"),
    "pf_theme_hint": ("“อัตโนมัติ” จะตามการตั้งค่าของระบบ", "“Auto” follows your system setting"),
    "pf_gpu_hint": ("ถ้าไม่แน่ใจให้เลือก “อัตโนมัติ” การใช้ CPU จะช้ามาก",
                    "Choose “Auto” if unsure. CPU mode is very slow."),
    "models_default": ("ค่าเริ่มต้น", "Default"),
    "models_checking": ("กำลังตรวจ…", "Checking…"),
    "models_ok": ("พร้อมใช้งาน", "Ready"),
    "models_bad": ("ไฟล์ขาดหรือเสียหาย", "Missing or corrupt"),
    "about_ok": ("พบ", "Found"),
    "about_missing": ("ไม่พบ", "Not found"),
    "about_settings": ("ไฟล์ตั้งค่า", "Settings file"),
    "about_credits": ("ต่อยอดจาก Flowframes โดย n00mkrad\nโมเดล RIFE โดย hzwer · rife-ncnn-vulkan โดย nihui · FFmpeg",
                      "Based on Flowframes by n00mkrad\nRIFE by hzwer · rife-ncnn-vulkan by nihui · FFmpeg"),
    "tip_path": ("ไฟล์วิดีโอหรือโฟลเดอร์ภาพที่ต้องการแปลง ลากมาวางในหน้าต่างได้",
                 "Video file or image folder to convert. You can also drop it onto the window."),
    "tip_out": ("โฟลเดอร์ที่จะบันทึกผลลัพธ์ เว้นว่างไว้เพื่อบันทึกข้างไฟล์ต้นฉบับ",
                "Where the result is saved. Leave empty to save next to the source."),
    "tip_preset": ("ชุดค่าที่ตั้งไว้ให้ ปรับตัวคูณเฟรม คุณภาพ และรูปแบบไฟล์พร้อมกัน",
                   "Ready-made combinations of frame multiplier, quality and output format."),
    "tip_model": ("เวอร์ชันของโมเดล RIFE ที่ใช้สร้างเฟรมใหม่ ทุกรุ่นเป็นโมเดลทั่วไป ใช้ค่าเริ่มต้นได้",
                  "RIFE model version used to create new frames. All are general-purpose; the default is a good choice."),
    "tip_format": ("MP4 คือวิดีโอ H.264 พร้อมเสียงเดิม PNG คือส่งออกเป็นภาพเรียงลำดับสำหรับตัดต่อต่อ",
                   "MP4 is H.264 video with the original audio. PNG exports a numbered image sequence for further editing."),
    "tip_fps": ("เฟรมเรตของต้นฉบับ แก้ไขได้เฉพาะเมื่อเลือกโฟลเดอร์ภาพ",
                "Frame rate of the source. Editable only for image folders."),
    "tip_factor": ("จำนวนเท่าของเฟรมที่ต้องการ ×2 ทำให้ fps เพิ่มเป็นสองเท่า ความยาวคลิปเท่าเดิม",
                   "How many times more frames. ×2 doubles the frame rate; the clip length stays the same."),
    "tip_quality": ("ควบคุมการบีบอัดวิดีโอ (CRF) คุณภาพสูงไฟล์จะใหญ่ขึ้น ไม่มีผลกับโหมด PNG",
                    "Controls video compression (CRF). Higher quality means a larger file. Not used in PNG mode."),
    "tip_run": ("เริ่มแปลง (Ctrl+Enter)", "Start converting (Ctrl+Enter)"),
    "tip_cancel": ("หยุดงานที่กำลังทำ (Esc)", "Stop the current job (Esc)"),
    "tip_reveal": ("เปิดโฟลเดอร์ที่เก็บผลลัพธ์", "Open the folder containing the result"),
    "tip_retry": ("เริ่มงานเดิมอีกครั้งด้วยค่าเดิม (Ctrl+R)", "Run the same job again with the same settings (Ctrl+R)"),
    "tip_sidebar": ("แสดง/ซ่อนแถบด้านข้าง (Ctrl+B)", "Show or hide the sidebar (Ctrl+B)"),
    "tip_recent": ("ไฟล์ที่เปิดล่าสุด", "Recently opened files"),
    "tip_history": ("ประวัติการแปลง (Ctrl+H)", "Conversion history (Ctrl+H)"),
})

STAGE_NAMES = {
    "Normalizing frames": ("กำลังเตรียมเฟรม", "Preparing frames"),
    "Extracting frames": ("กำลังแยกเฟรมจากวิดีโอ", "Extracting frames"),
    "Interpolating": ("กำลังสร้างเฟรมเพิ่มด้วย AI", "AI interpolation"),
    "Exporting frames": ("กำลังส่งออกเฟรม", "Exporting frames"),
    "Encoding": ("กำลังเข้ารหัสวิดีโอ", "Encoding"),
    "Done": ("เสร็จสมบูรณ์", "Completed"),
    "Cancelled": ("ยกเลิกแล้ว", "Cancelled"),
    "Error": ("ล้มเหลว", "Failed"),
}

STAGES_TH = {
    "Normalizing frames": "กำลังเตรียมเฟรม",
    "Extracting frames": "กำลังแยกเฟรมจากวิดีโอ",
    "Interpolating": "กำลังสร้างเฟรมเพิ่มด้วย AI",
    "Exporting frames": "กำลังส่งออกเฟรม",
    "Encoding": "กำลังเข้ารหัสวิดีโอ",
    "Done": "เสร็จแล้ว",
    "Cancelled": "ยกเลิกแล้ว",
    "Error": "เกิดข้อผิดพลาด",
}

_MSG_TH = [
    (re.compile(r"^Extracting (\d+) frames"), "กำลังแยก {0} เฟรมจากวิดีโอ..."),
    (re.compile(r"^Converting frames to (\S+) 8-bit RGB"), "กำลังแปลงเฟรมเป็น {0} (RGB 8 บิต)..."),
    (re.compile(r"^Using (\d+) frames from (.+)/$"), "ใช้ {0} เฟรมจากโฟลเดอร์ {1}"),
    (re.compile(r"^Interpolating (\d+) -> (\d+) frames \((.+)\)\.\.\."),
     "กำลังสร้างเฟรมเพิ่ม {0} → {1} เฟรม (โมเดล {2})..."),
    (re.compile(r"^Moving (\d+) frames to (.+)\.\.\.$", re.S), "กำลังย้าย {0} เฟรมไปที่ {1}..."),
    (re.compile(r"^Encoding at (\S+) fps"), "กำลังเข้ารหัสวิดีโอที่ {0} fps..."),
    (re.compile(r"^Saved: (.+)$", re.S), "บันทึกไฟล์แล้ว: {0}"),
    (re.compile(r"^Cancelled\.$"), "ยกเลิกแล้ว"),
    (re.compile(r"^Error: (.*)$", re.S), "เกิดข้อผิดพลาด: {0}"),
]


def tr_msg(msg: str, lang: str = "th") -> str:
    if lang != "th":
        return msg
    for rx, tpl in _MSG_TH:
        m = rx.match(msg)
        if m:
            return tpl.format(*m.groups())
    return msg


def fmt_fps(x: float) -> str:
    return str(int(round(x))) if abs(x - round(x)) < 0.005 else f"{x:.2f}"


def fmt_dur(s: float, lang: str = "th") -> str:
    th = lang == "th"
    sec, mnt, hr = ("วินาที", "นาที", "ชม.") if th else ("sec", "min", "h")
    s = max(0.0, s)
    if s < 10:
        return f"{s:.1f} {sec}"
    if s < 60:
        return f"{int(s)} {sec}"
    if s < 3600:
        return f"{int(s // 60)} {mnt} {int(s % 60)} {sec}"
    return f"{int(s // 3600)} {hr} {int(s % 3600 // 60)} {mnt}"


def fmt_size(n: float) -> str:
    for unit, div in (("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if n >= div:
            v = n / div
            return f"{v:.1f} {unit}" if v < 100 else f"{v:.0f} {unit}"
    return f"{int(n)} B"


# ---------- settings ----------
SETTINGS_PATH = Path(os.environ.get("APPDATA") or Path.home()) / "OpenFlowFrames" / "settings.json"
DEFAULTS = {"lang": "th", "theme": "system", "model": None, "factor": 2, "quality": 1, "out_mode": "mp4",
            "out_dir": "", "open": False, "sound": True, "flash": True, "gpu": "", "speed": {},
            "geometry": "", "sidebar_w": 350, "sidebar_hidden": False, "recent": [], "history": []}


def _fresh_defaults() -> dict:
    return {k: (list(v) if isinstance(v, list) else dict(v) if isinstance(v, dict) else v) for k, v in DEFAULTS.items()}


def load_settings() -> dict:
    s = _fresh_defaults()
    try:
        data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            s.update({k: v for k, v in data.items() if k in DEFAULTS})
    except Exception:
        pass
    if s["lang"] not in ("th", "en"):
        s["lang"] = "th"
    if s["theme"] not in ("system", "light", "dark"):
        s["theme"] = "system"
    if not isinstance(s["speed"], dict):
        s["speed"] = {}
    s["recent"] = [x for x in s["recent"] if isinstance(x, str)][:8] if isinstance(s["recent"], list) else []
    s["history"] = [x for x in s["history"] if isinstance(x, dict)][:50] if isinstance(s["history"], list) else []
    s["geometry"] = s["geometry"] if isinstance(s["geometry"], str) else ""
    s["sidebar_hidden"] = bool(s["sidebar_hidden"])
    try:
        s["sidebar_w"] = min(max(int(s["sidebar_w"]), 280), 520)
    except (TypeError, ValueError):
        s["sidebar_w"] = 350
    return s


def save_settings(s: dict):
    try:
        SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_PATH.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


# ---------- fonts ----------
FONT_CANDIDATES = ("Noto Sans Thai", "Noto Sans Thai UI", "Leelawadee UI", "Tahoma", "Segoe UI")


def _assets_dir() -> Path:
    roots = []
    if getattr(sys, "frozen", False):
        roots.append(Path(sys.executable).resolve().parent)
        if getattr(sys, "_MEIPASS", None):
            roots.append(Path(sys._MEIPASS))
    roots.append(Path(__file__).resolve().parents[1])
    for r in roots:
        if (r / "assets" / "fonts").is_dir():
            return r / "assets"
    return roots[-1] / "assets"


def load_bundled_fonts() -> int:
    """Register .ttf/.otf files from assets/fonts for this process only (Windows)."""
    loaded = 0
    fonts_dir = _assets_dir() / "fonts"
    if sys.platform == "win32" and fonts_dir.is_dir():
        for f in sorted(fonts_dir.glob("*.ttf")) + sorted(fonts_dir.glob("*.otf")):
            try:
                if ctk.FontManager.load_font(str(f)):
                    loaded += 1
            except Exception:
                pass
    return loaded


def pick_font_family(root) -> tuple[str, bool]:
    """(family, is_noto): Noto Sans Thai if available, else a Thai-capable system font."""
    installed = {f.lower(): f for f in tkfont.families(root)}
    for name in FONT_CANDIDATES:
        if name.lower() in installed:
            return installed[name.lower()], name.startswith("Noto Sans Thai")
    return "Segoe UI", False


def _rounded(img, radius: int):
    img = img.convert("RGBA")
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.width - 1, img.height - 1), radius=radius, fill=255)
    img.putalpha(mask)
    return img


class Tooltip:
    def __init__(self, app, widget, key):
        self.app, self.widget, self.key = app, widget, key
        self.tip = None
        self.job = None
        widget.bind("<Enter>", self._enter, add="+")
        widget.bind("<Leave>", self._leave, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _enter(self, _e=None):
        if self.tip or self.job:
            return
        self.job = self.widget.after(600, self._show)

    def _leave(self, e=None):
        if e is not None:
            try:
                w = self.widget
                if (w.winfo_rootx() <= e.x_root < w.winfo_rootx() + w.winfo_width()
                        and w.winfo_rooty() <= e.y_root < w.winfo_rooty() + w.winfo_height()):
                    return
            except Exception:
                pass
        self._hide()

    def _hide(self, _e=None):
        if self.job:
            try:
                self.widget.after_cancel(self.job)
            except Exception:
                pass
            self.job = None
        if self.tip:
            try:
                self.tip.destroy()
            except Exception:
                pass
            self.tip = None

    def _show(self):
        self.job = None
        try:
            tip = tk.Toplevel(self.widget)
            tip.wm_overrideredirect(True)
            tip.attributes("-topmost", True)
            tk.Label(tip, text=self.app._t(self.key), justify="left", wraplength=280,
                     bg=self.app._resolve(CARD), fg=self.app._resolve(TEXT), relief="solid", borderwidth=1,
                     padx=9, pady=6, font=(self.app.family, 10)).pack()
            tip.update_idletasks()
            x = self.widget.winfo_rootx()
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
            sw, sh = tip.winfo_screenwidth(), tip.winfo_screenheight()
            x = max(0, min(x, sw - tip.winfo_reqwidth() - 8))
            if y + tip.winfo_reqheight() > sh - 8:
                y = self.widget.winfo_rooty() - tip.winfo_reqheight() - 6
            tip.wm_geometry(f"+{x}+{y}")
            self.tip = tip
        except Exception:
            self.tip = None


class App(ctk.CTk, _DnDMixin):
    def __init__(self):
        load_bundled_fonts()
        self.settings = load_settings()
        self.lang = self.settings["lang"]
        ctk.set_appearance_mode(self.settings["theme"])
        ctk.set_default_color_theme("blue")
        super().__init__()
        self.title("OpenFlowFrames")
        self.geometry(self._initial_geometry())
        self.minsize(900, 620)
        self.configure(fg_color=WINDOW_BG)

        self.has_dnd = False
        if TkinterDnD is not None:
            try:
                self.TkdndVersion = TkinterDnD._require(self)
                self.has_dnd = True
            except Exception:
                self.has_dnd = False

        self.family, self.has_noto = pick_font_family(self)
        mk = lambda size, weight="normal": ctk.CTkFont(family=self.family, size=size, weight=weight)
        weight = "bold" if THAI_BOLD else "normal"
        self.f_body, self.f_small, self.f_cap = mk(13), mk(12), mk(11)
        self.f_bold, self.f_tile = mk(13, weight), mk(18, weight)
        self.f_title = mk(15, "bold")  # only used for the Latin app name
        self.f_big = mk(24, weight)

        self.video: engine.VideoInfo | None = None
        self.job: engine.InterpolationJob | None = None
        self.last_out: Path | None = None
        self.models = engine.load_models()
        self._events: queue.Queue = queue.Queue()
        self._i18n: list = []                       # (widget, key, attr) re-texted on language change
        self._quality_idx = min(max(int(self.settings["quality"]), 0), 3)
        self._preset_idx = 0
        self._est_cache: dict = {}
        self._sb_w = int(self.settings["sidebar_w"])
        self._sb_hidden = bool(self.settings["sidebar_hidden"])
        self._cur_stage = ""
        self._stage_t0 = 0.0
        self._ended = True
        self._hist = None
        self._hist_body = None
        self._prefs_cat = "general"
        self._prefs_btns = {}
        self._prefs_body = None
        self._model_status = {}
        self._tips = []
        self._prefs = None
        self._toasts: list = []
        self._bar_color = ACCENT
        self._frames_shown = None
        self._frames_tok = 0

        # queue / batch
        self.queue: list[Path] = []
        self._batch_index = 0
        self._batch_total = 0
        self._job_ok = False
        self._job_meta = ("", 1)
        self._last_job_info = None
        self._shutdown_after = False
        self._sub_core = ""
        self._sub_error = False

        # preview / playback state
        self._preview_src = None
        self._preview_img = None
        self._popup_preview_img = None
        self._preview_window = None
        self._popup_preview_label = None
        self._popup_caption = None
        self._popup_resize_job = None
        self._resize_job = None
        self._cmp_pair = None
        self._cmp_pos = 0.5
        self._scrub_job = None
        self._scrub_token = 0
        self._sb_anim_job = None
        self._player = None
        self._play_t0 = 0.0
        self._play_n = 0
        # animation state
        self._prog_target = self._prog_shown = 0.0
        self._prog_running = False
        self._fps_shown = None
        self._num_token = 0
        self._dot_state = "idle"
        self._phase = 0.0
        self._t0 = 0.0
        self._stage_key = "stage_idle"

        self.grid_columnconfigure(0, weight=0)
        self.grid_columnconfigure(1, weight=0)
        self.grid_columnconfigure(2, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._build_sidebar()
        self._build_handle()
        self._build_content()
        self._apply_saved()
        self._show_no_file()
        self._refresh_summary()
        self._refresh_quality_hint()
        self._update_toolbar()

        if self._sb_hidden:
            self.sb.grid_remove()
        self._add_tips()
        self.bind("<Control-o>", lambda e: self.browse())
        self.bind("<Control-Return>", lambda e: self.start())
        self.bind("<Escape>", lambda e: self._ask_cancel())
        self.bind("<Control-b>", lambda e: self._toggle_sidebar())
        self.bind("<Control-comma>", lambda e: self.open_prefs())
        self.bind("<Control-h>", lambda e: self.open_history())
        self.bind("<Control-r>", lambda e: self._retry())
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        if self.has_dnd:
            try:
                self.drop_target_register(DND_FILES)
                self.dnd_bind("<<Drop>>", self._on_drop)
                self.dnd_bind("<<DropEnter>>", self._on_drop_enter)
                self.dnd_bind("<<DropLeave>>", self._on_drop_leave)
            except Exception:
                self.has_dnd = False
                self._show_no_file()

        if not self.has_noto:
            self.log(self._t("log_font", f=self.family))
        if Image is None:
            self.log(self._t("log_pil"))

        self.after(35, self._poll_events)
        try:  # window fade-in
            self.attributes("-alpha", 0.0)
            self._tween(260, lambda e: self.attributes("-alpha", e))
        except Exception:
            pass

    # ---------- i18n ----------

    def _t(self, key, **kw):
        s = T[key][0 if self.lang == "th" else 1]
        return s.format(**kw) if kw else s

    def _reg(self, widget, key, attr="text"):
        self._i18n.append((widget, key, attr))
        return widget

    def _q_names(self):
        return [self._t(f"q{i}") for i in range(4)]

    def _preset_names(self):
        return [self._t(f"preset{i}") for i in range(len(PRESETS))]

    def _apply_language(self):
        alive = []
        for w, key, attr in self._i18n:
            try:
                w.configure(**{attr: self._t(key)})
                alive.append((w, key, attr))
            except Exception:
                pass  # widget was destroyed (e.g. the settings window)
        self._i18n = alive
        names = self._q_names()
        self.quality_seg.configure(values=names)
        self.quality_seg.set(names[self._quality_idx])
        pn = self._preset_names()
        self.preset_menu.configure(values=pn)
        self.preset_menu.set(pn[self._preset_idx])
        if self.video is None:
            self._show_no_file()
        else:
            self._show_video_info()
        if self._preview_src is None and self.video is not None:
            self.preview_label.configure(text=self._t("preview_ph"))
        if self._stage_key:
            self.stage_label.configure(text=self._t(self._stage_key))
        self._refresh_summary()
        self._refresh_quality_hint()
        self._update_toolbar()

    # ---------- animation helpers ----------

    def _tween(self, ms, step, done=None):
        """Call step(e) with eased e in 0..1 over `ms` milliseconds (~60 fps)."""
        t0 = time.perf_counter()

        def tick():
            t = min(1.0, (time.perf_counter() - t0) * 1000.0 / ms)
            step(1 - (1 - t) ** 3)  # ease-out cubic
            if t < 1.0:
                self.after(16, tick)
            elif done:
                done()

        tick()

    @staticmethod
    def _resolve(color):
        if isinstance(color, (tuple, list)):
            return color[1] if ctk.get_appearance_mode() == "Dark" else color[0]
        return color

    @staticmethod
    def _mix(c1: str, c2: str, t: float) -> str:
        a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
        b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
        return "#%02x%02x%02x" % tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))

    def _fade_text(self, label, color, bg=CARD, ms=340):
        """Fade a label's text in from its background colour."""
        c_from, c_to = self._resolve(bg), self._resolve(color)
        self._tween(ms, lambda e: label.configure(text_color=self._mix(c_from, c_to, e)),
                    lambda: label.configure(text_color=color))

    def _tint_bar(self, target):
        """Animate the progress bar colour (blue while working, green when done, red on error)."""
        c_from, c_to, token = self._resolve(self._bar_color), self._resolve(target), target
        self._bar_color = target
        if c_from == c_to:
            return
        self._tween(420, lambda e: self.progress.configure(progress_color=self._mix(c_from, c_to, e)),
                    lambda: self.progress.configure(progress_color=token) if self._bar_color is token else None)

    # ---------- toast notifications ----------

    def toast(self, title: str, msg: str = "", kind: str = "info", ms: int = 4200):
        """macOS-style banner that slides in at the top-right, stacks, and slides out."""
        color = {"info": ACCENT, "success": SUCCESS, "error": DANGER, "warn": ("#FF9500", "#FF9F0A")}[kind]
        frame = ctk.CTkFrame(self, fg_color=CARD, corner_radius=12, border_width=1,
                             border_color=HAIRLINE, width=340)
        frame.grid_columnconfigure(1, weight=1)
        dot = ctk.CTkLabel(frame, text="●", font=ctk.CTkFont(family=self.family, size=14),
                           text_color=color, width=18)
        dot.grid(row=0, column=0, rowspan=2, padx=(12, 2), pady=(10, 0), sticky="n")
        ttl = ctk.CTkLabel(frame, text=title, font=self.f_body, text_color=TEXT, anchor="w",
                           justify="left", wraplength=270)
        ttl.grid(row=0, column=1, sticky="w", padx=(0, 14), pady=(10, 10 if not msg else 0))
        widgets = [frame, dot, ttl]
        if msg:
            body = ctk.CTkLabel(frame, text=msg, font=self.f_small, text_color=TEXT2, anchor="w",
                                justify="left", wraplength=270)
            body.grid(row=1, column=1, sticky="w", padx=(0, 14), pady=(0, 10))
            widgets.append(body)
        try:
            scaling = self._get_window_scaling()
        except Exception:
            scaling = 1.0
        frame.update_idletasks()
        height = max(56.0, frame.winfo_reqheight() / scaling)
        item = {"frame": frame, "h": height, "y": -height - 14.0, "tok": 0, "dying": False, "timer": None,
                "title": title, "kind": kind}
        frame.place(relx=1.0, x=-22, y=int(item["y"]), anchor="ne")
        try:
            frame.lift()
        except Exception:
            pass
        for w in widgets:
            w.bind("<Button-1>", lambda _e, it=item: self._dismiss_toast(it))
        self._toasts.insert(0, item)  # newest on top
        while len(self._toasts) > 3:
            self._dismiss_toast(self._toasts[-1])
        item["timer"] = self.after(ms, lambda: self._dismiss_toast(item))
        self._layout_toasts()

    def _layout_toasts(self):
        y = 14.0
        for it in self._toasts:
            self._move_toast(it, y)
            y += it["h"] + 10

    def _move_toast(self, item, target, done=None):
        item["tok"] += 1
        tok, start = item["tok"], item["y"]

        def step(e):
            if tok == item["tok"]:
                item["y"] = start + (target - start) * e
                item["frame"].place(relx=1.0, x=-22, y=int(item["y"]), anchor="ne")

        self._tween(280, step, (lambda: done() if tok == item["tok"] else None) if done else None)

    def _dismiss_toast(self, item):
        if item["dying"]:
            return
        item["dying"] = True
        if item["timer"]:
            try:
                self.after_cancel(item["timer"])
            except Exception:
                pass
        if item in self._toasts:
            self._toasts.remove(item)
        self._move_toast(item, -item["h"] - 20, done=item["frame"].destroy)
        self._layout_toasts()

    def _set_progress(self, value: float):
        self._prog_target = value
        if value < self._prog_shown:  # jumping backwards (new job / reset): no easing
            self._prog_shown = value
            self._draw_progress()
        if not self._prog_running:
            self._prog_running = True
            self._progress_step()

    def _draw_progress(self):
        self.progress.set(self._prog_shown)
        self.percent_label.configure(text=f"{int(self._prog_shown * 100)}%")

    def _progress_step(self):
        d = self._prog_target - self._prog_shown
        if abs(d) < 0.0008:
            self._prog_shown = self._prog_target
            self._draw_progress()
            self._prog_running = False
            return
        self._prog_shown += d * 0.2
        self._draw_progress()
        self.after(16, self._progress_step)

    def _set_dot(self, state: str):
        self._dot_state = state
        if state == "run":
            self._pulse()
        else:
            self.dot.configure(text_color={"done": SUCCESS, "error": DANGER}.get(state, TEXT_DISABLED))

    def _pulse(self):
        if self._dot_state != "run":
            return
        self._phase += 0.18
        t = 0.3 + 0.7 * (math.sin(self._phase) + 1) / 2
        dark = ctk.get_appearance_mode() == "Dark"
        a = (0x0A, 0x84, 0xFF) if dark else (0x00, 0x7A, 0xFF)
        b = (0x2C, 0x2C, 0x2E) if dark else (0xFF, 0xFF, 0xFF)
        self.dot.configure(text_color="#%02x%02x%02x" % tuple(int(b[i] + (a[i] - b[i]) * t) for i in range(3)))
        self.after(40, self._pulse)

    # ---------- widget factories ----------

    def _label(self, parent, text="", key=None, **kw):
        kw.setdefault("font", self.f_body)
        kw.setdefault("text_color", TEXT)
        w = ctk.CTkLabel(parent, text=self._t(key) if key else text, **kw)
        return self._reg(w, key) if key else w

    def _card(self, parent, color=CARD):
        return ctk.CTkFrame(parent, fg_color=color, corner_radius=10, border_width=1, border_color=HAIRLINE)

    def _entry(self, parent, key=None, **kw):
        w = ctk.CTkEntry(parent, placeholder_text=self._t(key) if key else "", height=30, corner_radius=7,
                         border_width=0, fg_color=FIELD, text_color=TEXT, placeholder_text_color=TEXT2,
                         font=self.f_body, **kw)
        return self._reg(w, key, "placeholder_text") if key else w

    def _button(self, parent, key, command, primary=False, **kw):
        w = ctk.CTkButton(
            parent, text=self._t(key), command=command, height=kw.pop("height", 32), corner_radius=9,
            border_width=1, border_color=ACCENT_HOVER if primary else HAIRLINE,
            font=self.f_bold if primary else self.f_body,
            fg_color=ACCENT if primary else SECONDARY,
            hover_color=ACCENT_HOVER if primary else SECONDARY_HOVER,
            text_color="#FFFFFF" if primary else TEXT, text_color_disabled=TEXT_DISABLED, **kw)
        return self._reg(w, key)

    def _section(self, parent, key, row):
        self._label(parent, key=key, font=self.f_small, text_color=TEXT2, anchor="w").grid(
            row=row, column=0, sticky="ew", padx=(6, 0), pady=(0, 4))

    def _hairline(self, parent, row, padx=12):
        ctk.CTkFrame(parent, height=1, fg_color=HAIRLINE, corner_radius=0).grid(
            row=row, column=0, columnspan=2, sticky="ew", padx=padx)

    def _row(self, parent, r, key, make_widget, last=False):
        self._label(parent, key=key, anchor="w").grid(row=r * 2, column=0, sticky="w", padx=12, pady=7)
        widget = make_widget(parent)
        widget.grid(row=r * 2, column=1, sticky="e", padx=12, pady=7)
        if not last:
            self._hairline(parent, r * 2 + 1)
        return widget

    def _segmented(self, parent, values, command=None):
        return ctk.CTkSegmentedButton(
            parent, values=values, command=command, height=28, corner_radius=7, font=self.f_body,
            fg_color=SECONDARY, unselected_color=SECONDARY, unselected_hover_color=SECONDARY_HOVER,
            selected_color=SEGMENT_ON, selected_hover_color=SEGMENT_ON, text_color=TEXT,
            text_color_disabled=TEXT_DISABLED)

    def _switch(self, parent, setting, extra=None):
        sw = ctk.CTkSwitch(parent, text="", width=46, switch_width=38, switch_height=20,
                           progress_color=ACCENT, fg_color=HAIRLINE, button_color="#FFFFFF",
                           button_hover_color="#F2F2F7",
                           command=lambda: self._switch_toggled(setting, sw, extra))
        if (self.settings.get(setting) if extra is None else self._shutdown_after):
            sw.select()
        return sw

    def _switch_toggled(self, setting, sw, extra):
        if extra:  # non-persistent flag (shutdown)
            self._shutdown_after = bool(sw.get())
        else:
            self.settings[setting] = bool(sw.get())
            save_settings(self.settings)

    # ---------- layout ----------

    def _build_sidebar(self):
        sb = self.sb = tk.Frame(self, bg=self._resolve(SIDEBAR_BG), width=round(self._sb_w * self._scale()))
        sb.grid(row=0, column=0, sticky="nsw")
        sb.grid_propagate(False)
        sb.grid_columnconfigure(0, weight=1)

        head = ctk.CTkFrame(sb, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=20, pady=(14, 8))
        self._label(head, "OpenFlowFrames", font=self.f_title, anchor="w").grid(row=0, column=0, sticky="w")
        self._label(head, key="app_sub", font=self.f_small, text_color=TEXT2, anchor="w").grid(
            row=1, column=0, sticky="w")

        # settings scroll if the window is short; the action buttons below stay pinned
        body = ctk.CTkScrollableFrame(sb, fg_color="transparent", corner_radius=0,
                                      scrollbar_fg_color="transparent", scrollbar_button_color=HAIRLINE,
                                      scrollbar_button_hover_color=TEXT2)
        body.grid(row=1, column=0, sticky="nsew", padx=(8, 4))
        body.grid_columnconfigure(0, weight=1)
        sb.grid_rowconfigure(1, weight=1)

        # --- source ---
        self._section(body, "sec_source", 0)
        src = self._card(body, SIDEBAR_CARD)
        src.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        src.grid_columnconfigure((0, 1), weight=1, uniform="src")
        self.path_entry = self._entry(src, "path_ph")
        self.path_entry.grid(row=0, column=0, columnspan=2, sticky="ew", padx=10, pady=(10, 6))
        self._button(src, "btn_video", self.browse).grid(row=1, column=0, sticky="ew", padx=(10, 3), pady=(0, 6))
        self._button(src, "btn_folder", self.browse_dir).grid(row=1, column=1, sticky="ew", padx=(3, 10), pady=(0, 6))
        self.recent_btn = self._button(src, "btn_recent", self._show_recent)
        self.recent_btn.grid(row=2, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 10))

        # --- destination ---
        self._section(body, "sec_dest", 2)
        dst = self._card(body, SIDEBAR_CARD)
        dst.grid(row=3, column=0, sticky="ew", pady=(0, 12))
        dst.grid_columnconfigure(0, weight=1)
        self.out_entry = self._entry(dst, "out_ph")
        self.out_entry.grid(row=0, column=0, sticky="ew", padx=(10, 6), pady=10)
        self._button(dst, "btn_choose", self.browse_out_dir, width=64).grid(row=0, column=1, padx=(0, 10), pady=10)

        # --- conversion ---
        self._section(body, "sec_convert", 4)
        st = self._card(body, SIDEBAR_CARD)
        st.grid(row=5, column=0, sticky="ew", pady=(0, 12))
        st.grid_columnconfigure(0, weight=1)

        def make_preset(p):
            self.preset_menu = ctk.CTkOptionMenu(
                p, values=self._preset_names(), width=190, height=28, corner_radius=7, font=self.f_body,
                dropdown_font=self.f_body, fg_color=FIELD, button_color=FIELD,
                button_hover_color=SECONDARY_HOVER, text_color=TEXT, dropdown_fg_color=CARD,
                dropdown_text_color=TEXT, dropdown_hover_color=SECONDARY, command=self._preset_chosen)
            self.preset_menu.set(self._preset_names()[0])
            return self.preset_menu

        def make_model(p):
            self.model_menu = ctk.CTkOptionMenu(
                p, values=[m["name"] for m in self.models], width=150, height=28, corner_radius=7,
                font=self.f_body, dropdown_font=self.f_body, fg_color=FIELD, button_color=FIELD,
                button_hover_color=SECONDARY_HOVER, text_color=TEXT, dropdown_fg_color=CARD,
                dropdown_text_color=TEXT, dropdown_hover_color=SECONDARY, command=self._model_chosen)
            self.model_menu.set(engine.default_model(self.models)["name"])
            return self.model_menu

        def make_out_mode(p):
            self.out_mode_menu = self._segmented(p, ["MP4", "PNG"], command=self._out_mode_chosen)
            self.out_mode_menu.set("MP4")
            return self.out_mode_menu

        def make_fps(p):
            self.fps_entry = self._entry(p, width=76, justify="center")
            self.fps_entry.insert(0, "30")
            self.fps_entry.configure(state="disabled")  # editable only for frame-folder input
            self.fps_entry.bind("<FocusOut>", lambda _: self._fps_changed())
            self.fps_entry.bind("<Return>", lambda _: self._fps_changed())
            return self.fps_entry

        self._row(st, 0, "row_preset", make_preset)
        self._row(st, 1, "row_model", make_model)
        self._row(st, 2, "row_format", make_out_mode)
        self._row(st, 3, "row_fps", make_fps)

        self._label(st, key="lbl_factor", anchor="w").grid(row=8, column=0, columnspan=2, sticky="w", padx=12, pady=(9, 4))
        self.factor_menu = self._segmented(st, [f"×{f}" for f in FACTORS], command=self._factor_chosen)
        self.factor_menu.set("×2")
        self.factor_menu.grid(row=9, column=0, columnspan=2, sticky="ew", padx=12)
        self.factor_hint = self._label(st, "", font=self.f_cap, text_color=TEXT2, anchor="w", justify="left", wraplength=self._sb_w - 82)
        self.factor_hint.grid(row=10, column=0, columnspan=2, sticky="w", padx=12, pady=(5, 8))
        self._hairline(st, 11)

        self._label(st, key="lbl_quality", anchor="w").grid(row=12, column=0, columnspan=2, sticky="w", padx=12, pady=(9, 4))
        self.quality_seg = self._segmented(st, self._q_names(), command=self._quality_chosen)
        self.quality_seg.set(self._q_names()[self._quality_idx])
        self.quality_seg.grid(row=13, column=0, columnspan=2, sticky="ew", padx=12)
        self.quality_hint = self._label(st, "", font=self.f_cap, text_color=TEXT2, anchor="w", justify="left", wraplength=self._sb_w - 82)
        self.quality_hint.grid(row=14, column=0, columnspan=2, sticky="w", padx=12, pady=(5, 10))

        # --- pinned actions ---
        act = ctk.CTkFrame(sb, fg_color="transparent")
        act.grid(row=2, column=0, sticky="ew", padx=20, pady=(8, 0))
        act.grid_columnconfigure(0, weight=1)
        self.run_btn = self._button(act, "btn_run", self.start, primary=True, height=38)
        self.run_btn.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        sub = ctk.CTkFrame(act, fg_color="transparent")
        sub.grid(row=1, column=0, sticky="ew")
        sub.grid_columnconfigure((0, 1), weight=1, uniform="sub")
        self.cancel_btn = self._button(sub, "btn_cancel", self._ask_cancel, state="disabled")
        self.cancel_btn.grid(row=0, column=0, sticky="ew", padx=(0, 3))
        self.open_btn = self._button(sub, "btn_reveal", self.open_output, state="disabled")
        self.open_btn.grid(row=0, column=1, sticky="ew", padx=(3, 0))

        foot = ctk.CTkFrame(sb, fg_color="transparent")
        foot.grid(row=3, column=0, sticky="ew", padx=20, pady=(8, 12))
        foot.grid_columnconfigure((0, 1), weight=1, uniform="ft")
        self.history_btn = self._button(foot, "btn_history", self.open_history)
        self.history_btn.grid(row=0, column=0, sticky="ew", padx=(0, 3))
        self._button(foot, "btn_prefs", self.open_prefs).grid(row=0, column=1, sticky="ew", padx=(3, 0))

    def _tile(self, parent, row, col, key, accent=False):
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.grid(row=row, column=col, sticky="ew", padx=14, pady=(10 if row == 0 else 2, 4))
        self._label(box, key=key, font=self.f_cap, text_color=TEXT2, anchor="w").grid(row=0, column=0, sticky="w")
        val = self._label(box, "—", font=self.f_tile, text_color=ACCENT if accent else TEXT, anchor="w")
        val.grid(row=1, column=0, sticky="w")
        return val

    def _metric(self, parent, col, key):
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.grid(row=0, column=col, sticky="w", padx=(0, 24))
        self._label(box, key=key, font=self.f_cap, text_color=TEXT2, anchor="w").grid(row=0, column=0, sticky="w")
        val = self._label(box, "—", font=self.f_small, anchor="w")
        val.grid(row=1, column=0, sticky="w")
        return val

    def _build_content(self):
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=2, sticky="nsew", padx=22, pady=(18, 16))
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(2, weight=1)

        self.title_label = self._label(right, "", font=self.f_big, anchor="w")
        self.title_label.grid(row=0, column=0, sticky="ew")
        self.sb_btn = ctk.CTkButton(right, text="☰", width=34, height=28, corner_radius=7, font=self.f_body,
                                    fg_color=SECONDARY, hover_color=SECONDARY_HOVER, text_color=TEXT,
                                    command=self._toggle_sidebar)
        self.sb_btn.grid(row=0, column=1, rowspan=2, sticky="ne", padx=(8, 0))
        self.sub_label = self._label(right, "", font=self.f_small, text_color=TEXT2, anchor="w", justify="left")
        self.sub_label.grid(row=1, column=0, sticky="ew", pady=(0, 10))

        # preview "screen"
        self.screen = ctk.CTkFrame(right, fg_color=SCREEN, corner_radius=10, border_width=0, border_color=ACCENT)
        self.screen.grid(row=2, column=0, sticky="nsew", pady=(0, 10))
        self.screen.grid_columnconfigure(0, weight=1)
        self.screen.grid_rowconfigure(0, weight=1)
        self.preview_holder = ctk.CTkFrame(self.screen, fg_color="transparent")
        self.preview_holder.grid(row=0, column=0, sticky="nsew", padx=10, pady=(10, 0))
        self.preview_label = ctk.CTkLabel(self.preview_holder, text=self._t("preview_ph"), font=self.f_body,
                                          text_color="#8E8E93", justify="center")
        self.preview_label.place(relx=0.5, rely=0.5, anchor="center")
        self.empty_btn = self._button(self.preview_holder, "btn_video", self.browse, primary=True, width=170, height=34)
        self.preview_holder.bind("<Configure>", self._on_preview_resize)
        self.popout_btn = ctk.CTkButton(self.screen, text="↗", width=32, height=28, corner_radius=9,
                                        border_width=1, border_color=HAIRLINE, fg_color=SECONDARY,
                                        hover_color=SECONDARY_HOVER, text_color=TEXT, font=self.f_body,
                                        command=self._open_preview_window)
        self.popout_btn.place(relx=1.0, rely=0.0, anchor="ne", x=-12, y=12)
        self.preview_caption = ctk.CTkLabel(self.screen, text="", font=self.f_small, text_color=ON_SCREEN, height=24)
        self.preview_caption.grid(row=1, column=0, pady=(2, 0))

        # toolbar under the preview: scrub slider | compare slider | play button
        self.toolbar = ctk.CTkFrame(self.screen, fg_color="transparent")
        self.toolbar.grid(row=2, column=0, sticky="ew", padx=12, pady=(2, 10))
        self.toolbar.grid_columnconfigure(0, weight=1)
        self.scrub_frame, self.scrub_slider = self._slider_box("scrub_lbl", 0.0, self._scrub_changed)
        self.cmp_frame, self.cmp_slider = self._slider_box("cmp_lbl", 0.5, self._cmp_changed)
        self.play_btn = self._button(self.toolbar, "btn_play", self._toggle_play, width=130)

        # summary tiles (clear before/after numbers) + estimate
        summary = self._card(right)
        summary.grid(row=3, column=0, sticky="ew", pady=(0, 10))
        summary.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="tile")
        self.t_res = self._tile(summary, 0, 0, "tile_res")
        self.t_codec = self._tile(summary, 0, 1, "tile_codec")
        self.t_size = self._tile(summary, 0, 2, "tile_size")
        self.t_dur = self._tile(summary, 0, 3, "tile_dur")
        self.t_fps_in = self._tile(summary, 1, 0, "tile_fps_in")
        self.t_fps_out = self._tile(summary, 1, 1, "tile_fps_out", accent=True)
        self.t_frames_in = self._tile(summary, 1, 2, "tile_frames_in")
        self.t_frames_out = self._tile(summary, 1, 3, "tile_frames_out")
        self._tile_labels = (self.t_res, self.t_codec, self.t_size, self.t_dur, self.t_fps_in, self.t_fps_out,
                             self.t_frames_in, self.t_frames_out)
        self.est_label = self._label(summary, "", font=self.f_cap, text_color=TEXT2, anchor="w")
        self.est_label.grid(row=2, column=0, columnspan=4, sticky="w", padx=14, pady=(2, 9))

        # status + progress
        status = self._card(right)
        status.grid(row=4, column=0, sticky="ew", pady=(0, 10))
        status.grid_columnconfigure(1, weight=1)
        self.dot = self._label(status, "●", font=ctk.CTkFont(family=self.family, size=14), text_color=TEXT_DISABLED, width=16)
        self.dot.grid(row=0, column=0, padx=(14, 4), pady=(10, 2))
        self.stage_label = self._label(status, "", font=self.f_bold, anchor="w")
        self.stage_label.configure(text=self._t("stage_idle"))
        self.stage_label.grid(row=0, column=1, sticky="w", pady=(10, 2))
        self.percent_label = self._label(status, "0%", font=self.f_bold, text_color=TEXT2)
        self.percent_label.grid(row=0, column=2, sticky="e", padx=14, pady=(10, 2))
        self.progress = ctk.CTkProgressBar(status, height=6, corner_radius=3, fg_color=HAIRLINE, progress_color=ACCENT)
        self.progress.set(0)
        self.progress.grid(row=1, column=0, columnspan=3, sticky="ew", padx=14, pady=(2, 4))
        mets = ctk.CTkFrame(status, fg_color="transparent")
        mets.grid(row=2, column=0, columnspan=2, sticky="w", padx=14, pady=(2, 10))
        self.m_elapsed = self._metric(mets, 0, "m_elapsed")
        self.m_eta = self._metric(mets, 1, "m_eta")
        self.m_speed = self._metric(mets, 2, "m_speed")
        self.retry_btn = self._button(status, "btn_retry", self.start, width=110, height=26)
        self.retry_btn.grid(row=2, column=2, sticky="e", padx=14, pady=(2, 10))
        self.retry_btn.grid_remove()

        self.log_box = ctk.CTkTextbox(right, state="disabled", height=90, corner_radius=10, border_width=1,
                                      border_color=HAIRLINE, fg_color=CARD, text_color=TEXT, font=self.f_small)
        self.log_box.grid(row=5, column=0, sticky="ew")

    def _slider_box(self, key, initial, command):
        box = ctk.CTkFrame(self.toolbar, fg_color="transparent")
        box.grid_columnconfigure(1, weight=1)
        lbl = ctk.CTkLabel(box, text=self._t(key), font=self.f_small, text_color=ON_SCREEN)
        self._reg(lbl, key)
        lbl.grid(row=0, column=0, padx=(2, 12))
        slider = ctk.CTkSlider(box, from_=0, to=1, height=16, command=command, fg_color="#48484A",
                               progress_color=ACCENT, button_color="#FFFFFF", button_hover_color="#F2F2F7")
        slider.set(initial)
        slider.grid(row=0, column=1, sticky="ew")
        return box, slider

    def _update_toolbar(self):
        running = self.job is not None
        playing = self._player is not None
        have_out = bool(self.last_out and self.last_out.suffix.lower() == ".mp4" and self.last_out.exists())
        show_scrub = bool(self.video and not running and not playing and Image is not None)
        show_cmp = bool(running and self._cmp_pair is not None)
        for frame, show in ((self.scrub_frame, show_scrub), (self.cmp_frame, show_cmp)):
            if show:
                frame.grid(row=0, column=0, sticky="ew")
            else:
                frame.grid_remove()
        if have_out and not running and Image is not None:
            self.play_btn.configure(text=self._t("btn_stop" if playing else "btn_play"))
            self.play_btn.grid(row=0, column=1, padx=(10, 0))
        else:
            self.play_btn.grid_remove()

    # ---------- chosen-callbacks / presets ----------

    def _factor(self) -> int:
        return int(self.factor_menu.get().lstrip("×"))

    def _mode(self) -> str:
        return "png" if self.out_mode_menu.get() == "PNG" else "mp4"

    def _crf(self) -> int:
        return QUALITY_CRF[self._quality_idx]

    def _to_custom(self):
        self._preset_idx = 0
        self.preset_menu.set(self._preset_names()[0])

    def _preset_chosen(self, name):
        idx = self._preset_names().index(name)
        self._preset_idx = idx
        if idx == 0:
            return
        factor, quality, mode = PRESETS[idx]
        self.factor_menu.set(f"×{factor}")
        self._quality_idx = quality
        self.quality_seg.set(self._q_names()[quality])
        self.out_mode_menu.set("PNG" if mode == "png" else "MP4")
        self.quality_seg.configure(state="disabled" if mode == "png" else "normal")
        self._refresh_summary(True)
        self._refresh_quality_hint()
        self._save()
        self.toast(self._t("toast_preset"), name, ms=2400)

    def _factor_chosen(self, _value):
        self._to_custom()
        self._refresh_summary(True)
        self._save()

    def _quality_chosen(self, value):
        self._quality_idx = self._q_names().index(value)
        self._to_custom()
        self._refresh_quality_hint()
        self._save()

    def _out_mode_chosen(self, value):
        self._to_custom()
        self.quality_seg.configure(state="disabled" if value == "PNG" else "normal")
        self._refresh_quality_hint()
        self._save()

    def _model_chosen(self, _value):
        self._refresh_estimate()
        self._save()

    def _apply_saved(self):
        s = self.settings
        if s["model"] in [m["name"] for m in self.models]:
            self.model_menu.set(s["model"])
        if s["factor"] in FACTORS:
            self.factor_menu.set(f"×{s['factor']}")
        self.out_mode_menu.set("PNG" if s["out_mode"] == "png" else "MP4")
        self.quality_seg.set(self._q_names()[self._quality_idx])
        self.quality_seg.configure(state="disabled" if s["out_mode"] == "png" else "normal")
        if s["out_dir"] and Path(s["out_dir"]).is_dir():
            self.out_entry.insert(0, s["out_dir"])

    def _save(self):
        s = self.settings
        s.update(model=self.model_menu.get(), factor=self._factor(), quality=self._quality_idx,
                 out_mode=self._mode(), out_dir=self.out_entry.get().strip(), lang=self.lang)
        save_settings(s)

    def _on_close(self):
        if self.job:
            self._confirm(self._t("cf_quit_title"), self._t("cf_quit_msg"), "cf_quit_ok", self._quit_now, danger=True)
            return
        self._quit_now()

    def _quit_now(self):
        busy = self.job is not None
        if busy:
            self.queue.clear()
            self.job.cancel()
        self._stop_player()
        self._save_layout()
        self._save()
        if busy:
            self.after(900, self.destroy)
        else:
            self.destroy()

    def _scale(self) -> float:
        try:
            return float(self._get_window_scaling())
        except Exception:
            return 1.0

    def _initial_geometry(self) -> str:
        m = re.fullmatch(r"(\d+)x(\d+)(?:\+(-?\d+)\+(-?\d+))?", str(self.settings.get("geometry", "")))
        if not m:
            return "1140x780"
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w, h = min(max(int(m[1]), 900), sw), min(max(int(m[2]), 620), sh)
        if m[3] is None:
            return f"{w}x{h}"
        x, y = int(m[3]), int(m[4])
        if x < -50 or y < 0 or x > sw - 120 or y > sh - 120:
            return f"{w}x{h}"
        return f"{w}x{h}+{x}+{y}"

    def _save_layout(self):
        try:
            if self.state() == "normal":
                sc = self._scale()
                self.settings["geometry"] = (f"{int(self.winfo_width() / sc)}x{int(self.winfo_height() / sc)}"
                                             f"+{self.winfo_x()}+{self.winfo_y()}")
        except Exception:
            pass
        self.settings["sidebar_w"] = self._sb_w
        self.settings["sidebar_hidden"] = self._sb_hidden

    def _build_handle(self):
        h = ctk.CTkFrame(self, width=7, fg_color=WINDOW_BG, corner_radius=0)
        h.grid(row=0, column=1, sticky="ns")
        line = ctk.CTkFrame(h, width=1, fg_color=HAIRLINE, corner_radius=0)
        line.place(relx=0.5, rely=0, relheight=1, anchor="n")
        for w in (h, line):
            try:
                tk.Frame.configure(w, cursor="sb_h_double_arrow")
            except Exception:
                pass
            w.bind("<B1-Motion>", self._drag_sb)
            w.bind("<ButtonRelease-1>", lambda e: self._save_layout_soft())
            w.bind("<Double-Button-1>", lambda e: self._toggle_sidebar())
        self._handle = h

    def _drag_sb(self, e):
        if self._sb_hidden:
            return
        sc = self._scale()
        total = self.winfo_width() / sc
        w = int(min(max((e.x_root - self.sb.winfo_rootx()) / sc, 280), 520, total - 460))
        if abs(w - self._sb_w) >= 2:
            self._apply_sb_width(w)

    def _apply_sb_width(self, w):
        self._sb_w = w
        self.sb.configure(width=round(w * self._scale()))
        for lbl in (self.factor_hint, self.quality_hint):
            lbl.configure(wraplength=w - 82)

    def _save_layout_soft(self):
        self.settings["sidebar_w"] = self._sb_w
        save_settings(self.settings)

    def _toggle_sidebar(self):
        was_visible = bool(self.sb.winfo_manager())
        if self._sb_anim_job:
            self.after_cancel(self._sb_anim_job)
            self._sb_anim_job = None

        target_hidden = not self._sb_hidden
        self._sb_hidden = target_hidden
        if not target_hidden and not was_visible:
            self.sb.grid()
            self.sb.configure(width=max(1, round(self._scale())))
            start = 1
        else:
            try:
                start = self.sb.winfo_width() / self._scale()
            except (TypeError, ValueError, ZeroDivisionError):
                start = self._sb_w if was_visible else 1
        end = 1 if target_hidden else self._sb_w
        started = time.monotonic()
        duration = 420

        def step():
            t = min((time.monotonic() - started) / (duration / 1000), 1.0)
            eased = 0.5 - 0.5 * math.cos(math.pi * t)
            width = max(1, round(start + (end - start) * eased))
            self.sb.configure(width=max(1, round(width * self._scale())))
            if t < 1:
                self._sb_anim_job = self.after(8, step)
                return
            self._sb_anim_job = None
            if target_hidden:
                self.sb.grid_remove()
            else:
                self.sb.configure(width=round(self._sb_w * self._scale()))
            self.settings["sidebar_hidden"] = self._sb_hidden
            save_settings(self.settings)

        step()

    def _add_tips(self):
        pairs = [(self.path_entry, "tip_path"), (self.out_entry, "tip_out"), (self.preset_menu, "tip_preset"),
                 (self.model_menu, "tip_model"), (self.out_mode_menu, "tip_format"), (self.fps_entry, "tip_fps"),
                 (self.factor_menu, "tip_factor"), (self.quality_seg, "tip_quality"), (self.run_btn, "tip_run"),
                 (self.cancel_btn, "tip_cancel"), (self.open_btn, "tip_reveal"), (self.retry_btn, "tip_retry"),
                 (self.sb_btn, "tip_sidebar"), (self.recent_btn, "tip_recent"), (self.history_btn, "tip_history")]
        for w, k in pairs:
            try:
                self._tips.append(Tooltip(self, w, k))
            except Exception:
                pass

    def _confirm(self, title, msg, ok_key, on_ok, danger=False):
        win = ctk.CTkToplevel(self)
        win.title(title)
        win.geometry("400x170")
        win.resizable(False, False)
        win.configure(fg_color=WINDOW_BG)
        win.transient(self)
        ctk.CTkLabel(win, text=msg, font=self.f_body, text_color=TEXT, wraplength=350, justify="left",
                     anchor="w").pack(padx=24, pady=(24, 12), anchor="w")
        row = ctk.CTkFrame(win, fg_color="transparent")
        row.pack(side="bottom", fill="x", padx=24, pady=(0, 18))
        row.grid_columnconfigure((0, 1), weight=1, uniform="cf")

        def ok():
            win.destroy()
            on_ok()

        ctk.CTkButton(row, text=self._t("cf_back"), command=win.destroy, height=30, corner_radius=7, font=self.f_body,
                      fg_color=SECONDARY, hover_color=SECONDARY_HOVER, text_color=TEXT).grid(
            row=0, column=0, sticky="ew", padx=(0, 4))
        ctk.CTkButton(row, text=self._t(ok_key), command=ok, height=30, corner_radius=7, font=self.f_bold,
                      fg_color=DANGER if danger else ACCENT, hover_color=DANGER if danger else ACCENT_HOVER,
                      text_color="#FFFFFF").grid(row=0, column=1, sticky="ew", padx=(4, 0))

        def focus():
            try:
                win.lift()
                win.grab_set()
            except Exception:
                pass

        win.after(80, focus)

    def _ask_cancel(self):
        if self.job:
            self._confirm(self._t("cf_stop_title"), self._t("cf_stop_msg"), "cf_stop_ok", self.cancel, danger=True)

    def _retry(self):
        if not self.job and self.video:
            self.start()

    def _remember(self, path):
        r = [x for x in self.settings["recent"] if x != str(path)]
        r.insert(0, str(path))
        self.settings["recent"] = r[:8]
        save_settings(self.settings)

    def _clear_recent(self):
        self.settings["recent"] = []
        save_settings(self.settings)

    def _show_recent(self):
        m = tk.Menu(self, tearoff=0)
        items = [p for p in self.settings["recent"] if Path(p).exists()]
        if not items:
            m.add_command(label=self._t("recent_empty"), state="disabled")
        for pth in items:
            m.add_command(label=Path(pth).name, command=lambda q=pth: self._add_inputs([Path(q)]))
        if items:
            m.add_separator()
            m.add_command(label=self._t("recent_clear"), command=self._clear_recent)
        try:
            m.tk_popup(self.recent_btn.winfo_rootx(), self.recent_btn.winfo_rooty() + self.recent_btn.winfo_height())
        finally:
            m.grab_release()

    def _add_history(self, status, elapsed):
        j = self.job
        if not j:
            return
        h = self.settings["history"]
        h.insert(0, {"name": j.video.path.name, "out": str(j.out_path), "model": j.model["name"],
                     "factor": j.factor, "status": status, "secs": round(elapsed, 1),
                     "ts": time.strftime("%Y-%m-%d %H:%M")})
        del h[50:]
        save_settings(self.settings)

    def open_history(self):
        if self._hist is not None:
            try:
                if self._hist.winfo_exists():
                    self._hist.lift()
                    return
            except Exception:
                pass
        win = ctk.CTkToplevel(self)
        self._hist = win
        win.title(self._t("hist_title"))
        win.geometry("580x440")
        win.minsize(440, 300)
        win.configure(fg_color=WINDOW_BG)
        win.transient(self)
        win.grid_columnconfigure(0, weight=1)
        win.grid_rowconfigure(0, weight=1)
        self._hist_body = ctk.CTkScrollableFrame(win, fg_color="transparent")
        self._hist_body.grid(row=0, column=0, sticky="nsew", padx=12, pady=(12, 6))
        self._hist_body.grid_columnconfigure(0, weight=1)
        bar = ctk.CTkFrame(win, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 14))
        bar.grid_columnconfigure((0, 1), weight=1, uniform="hb")
        self._button(bar, "hist_clear", lambda: self._confirm(
            self._t("hist_clear"), self._t("hist_clear_msg"), "hist_clear", self._clear_history, danger=True)).grid(
            row=0, column=0, sticky="ew", padx=(0, 4))
        self._button(bar, "pf_close", win.destroy, primary=True).grid(row=0, column=1, sticky="ew", padx=(4, 0))
        self._fill_history()
        self.after(60, win.lift)

    def _fill_history(self):
        body = self._hist_body
        try:
            for w in body.winfo_children():
                w.destroy()
        except Exception:
            return
        items = self.settings["history"]
        if not items:
            ctk.CTkLabel(body, text=self._t("hist_empty"), font=self.f_body, text_color=TEXT2).grid(
                row=0, column=0, pady=80)
            return
        card = self._card(body)
        card.grid(row=0, column=0, sticky="ew")
        card.grid_columnconfigure(1, weight=1)
        names = {"done": "hist_ok", "error": "hist_fail", "cancelled": "hist_cancel"}
        for i, h in enumerate(items):
            st = h.get("status", "")
            color = {"done": SUCCESS, "error": DANGER}.get(st, TEXT_DISABLED)
            ctk.CTkLabel(card, text="●", font=self.f_body, text_color=color, width=16).grid(
                row=i * 2, column=0, rowspan=1, padx=(12, 2), pady=8, sticky="n")
            box = ctk.CTkFrame(card, fg_color="transparent")
            box.grid(row=i * 2, column=1, sticky="ew", pady=6)
            ctk.CTkLabel(box, text=str(h.get("name", "")), font=self.f_body, text_color=TEXT, anchor="w").grid(
                row=0, column=0, sticky="w")
            detail = (f"{h.get('model', '')}  ·  ×{h.get('factor', '')}  ·  {self._t(names.get(st, 'hist_cancel'))}"
                      f"  ·  {h.get('ts', '')}  ·  {fmt_dur(float(h.get('secs', 0) or 0), self.lang)}")
            ctk.CTkLabel(box, text=detail, font=self.f_cap, text_color=TEXT2, anchor="w").grid(
                row=1, column=0, sticky="w")
            out = h.get("out", "")
            if st == "done" and out and Path(out).exists():
                ctk.CTkButton(card, text=self._t("hist_show"), width=60, height=26, corner_radius=7, font=self.f_small,
                              fg_color=SECONDARY, hover_color=SECONDARY_HOVER, text_color=TEXT,
                              command=lambda q=out: self._reveal(Path(q))).grid(row=i * 2, column=2, padx=12)
            if i < len(items) - 1:
                self._hairline(card, i * 2 + 1)

    def _clear_history(self):
        self.settings["history"] = []
        save_settings(self.settings)
        if self._hist is not None:
            try:
                if self._hist.winfo_exists():
                    self._fill_history()
            except Exception:
                pass

    # ---------- summary / hints ----------

    def _refresh_quality_hint(self):
        if self._mode() == "png":
            self.quality_hint.configure(text=self._t("crf_png"))
        else:
            self.quality_hint.configure(text=f"{self._t(f'qd{self._quality_idx}')}  ·  CRF {self._crf()}")
        self._refresh_estimate()

    def _refresh_summary(self, animate=False):
        f = self._factor()
        v = self.video
        if not v:
            self.factor_hint.configure(text=f"×{f}  {self._t(f'fh{f}')}\n{self._t(f'ex{f}')}  ·  {self._t('same')}")
            for lbl in self._tile_labels:
                lbl.configure(text="—")
            self._fps_shown = None
            self._frames_shown = None
            self._refresh_estimate()
            return
        in_fps = v.fps_float
        out_fps = in_fps * f
        self.factor_hint.configure(
            text=f"×{f}  {self._t(f'fh{f}')}\n{fmt_fps(in_fps)} → {fmt_fps(out_fps)} fps  ·  {self._t('same')}")
        self.t_res.configure(text=f"{v.width}×{v.height}")
        self.t_codec.configure(text=v.codec.upper() if v.codec else "—")
        self.t_size.configure(text=fmt_size(v.size_bytes) if v.size_bytes else "—")
        self.t_fps_in.configure(text=f"{fmt_fps(in_fps)} fps")
        self.t_frames_in.configure(text=f"{v.frame_count:,}" if v.frame_count else "—")
        self._animate_frames(v.frame_count, v.frame_count * f, animate)
        self.t_dur.configure(text=fmt_dur(v.frame_count / in_fps, self.lang) if in_fps > 0 and v.frame_count else "—")
        self._animate_fps(in_fps, out_fps, animate)
        self._refresh_estimate()

    def _refresh_estimate(self):
        v = self.video
        if not v:
            self.est_label.configure(text="")
            return
        f, mode, crf = self._factor(), self._mode(), self._crf()
        key = (str(v.path), f, crf, mode)
        if key not in self._est_cache:
            self._est_cache[key] = engine.estimate_output_bytes(v, f, crf, mode)
        size = fmt_size(self._est_cache[key])
        spf = self.settings["speed"].get(self.model_menu.get())
        if spf:
            self.est_label.configure(text=self._t("est_full", size=size, time=fmt_dur(v.frame_count * f * spf, self.lang)))
        else:
            self.est_label.configure(text=self._t("est_size", size=size))

    def _animate_frames(self, n_in, n_out, animate):
        if not n_in:
            self.t_frames_out.configure(text="—")
            return
        start = self._frames_shown if (animate and self._frames_shown is not None) else n_in
        self._frames_tok += 1
        tok = self._frames_tok

        def step(e):
            if tok != self._frames_tok:
                return
            cur = start + (n_out - start) * e
            self.t_frames_out.configure(text=f"{n_out if e >= 1 else int(cur):,}")
            self._frames_shown = cur

        self._tween(380, step)

    def _animate_fps(self, in_fps, out_fps, animate):
        start = self._fps_shown if (animate and self._fps_shown is not None) else in_fps
        self._num_token += 1
        tok = self._num_token

        def step(e):
            if tok != self._num_token:
                return
            cur = start + (out_fps - start) * e
            shown = fmt_fps(out_fps) if e >= 1 else f"{cur:.0f}"
            self.t_fps_out.configure(text=f"{shown} fps")
            self._fps_shown = cur

        self._tween(380, step)

    # ---------- UI helpers ----------

    def log(self, msg: str):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", msg + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _set_fps_entry(self, text: str, editable: bool):
        self.fps_entry.configure(state="normal")
        self.fps_entry.delete(0, "end")
        self.fps_entry.insert(0, text)
        self.fps_entry.configure(state="normal" if editable else "disabled")

    def _fps_changed(self):
        if self.video and self.video.is_frames:
            self.load_input(self.video.path)

    def _get_fps(self) -> float:
        try:
            fps = float(self.fps_entry.get().replace(",", "."))
            return fps if fps > 0 else 30.0
        except ValueError:
            return 30.0

    def _set_path_text(self, path: Path):
        self.path_entry.delete(0, "end")
        self.path_entry.insert(0, str(path))

    # ---------- preview ----------

    def _show_preview(self, pil_img, caption: str | None = None):
        """Show a frame immediately (no transition: the preview steps frame by frame)."""
        if Image is None or pil_img is None:
            return
        self._preview_src = pil_img
        if caption is not None:
            self.preview_caption.configure(text=caption)
        self._render_preview()

    def _on_preview_resize(self, _event=None):
        if self._resize_job:
            self.after_cancel(self._resize_job)
        self._resize_job = self.after(80, self._render_preview)

    def _render_preview(self):
        self._resize_job = None
        img = self._preview_src
        if img is None or Image is None or ImageTk is None:
            return

        def render(label, holder, image_attr, max_side=None):
            w = max(holder.winfo_width() - 8, 1)
            h = max(holder.winfo_height() - 8, 1)
            if w <= 1 or h <= 1:
                return
            scale = min(w / img.width, h / img.height)
            if max_side:
                scale = min(scale, max_side / max(img.width, img.height))
            size = (max(1, int(img.width * scale)), max(1, int(img.height * scale)))
            shown = img.resize(size, Image.Resampling.BILINEAR)
            shown = _rounded(shown, max(4, int(8 * min(self._scale(), 2))))
            photo = ImageTk.PhotoImage(shown)
            label.configure(image=photo, text="")
            setattr(self, image_attr, photo)

        render(self.preview_label, self.preview_holder, "_preview_img")
        self.preview_label.place(relx=0.5, rely=0.5, anchor="center")
        self.empty_btn.place_forget()
        if self._preview_window and self._preview_window.winfo_exists() and self._popup_preview_label:
            render(self._popup_preview_label, self._popup_preview_label.master, "_popup_preview_img", max_side=1280)
            if self._popup_caption:
                self._popup_caption.configure(text=self.preview_caption.cget("text"))

    def _open_preview_window(self):
        if self._preview_window and self._preview_window.winfo_exists():
            self._preview_window.deiconify()
            self._preview_window.lift()
            self._preview_window.focus_force()
            self._render_preview()
            return
        win = ctk.CTkToplevel(self)
        self._preview_window = win
        win.title("OpenFlowFrames · Preview")
        win.geometry("1180x760")
        win.minsize(720, 480)
        win.configure(fg_color=SCREEN)
        win.grid_columnconfigure(0, weight=1)
        win.grid_rowconfigure(0, weight=1)
        label = ctk.CTkLabel(win, text="", fg_color=SCREEN, text_color=ON_SCREEN)
        label.grid(row=0, column=0, sticky="nsew", padx=12, pady=(12, 2))
        self._popup_preview_label = label
        caption = ctk.CTkLabel(win, text=self.preview_caption.cget("text"), font=self.f_small,
                               text_color=ON_SCREEN, fg_color=SCREEN, height=28)
        caption.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 8))
        self._popup_caption = caption
        win.bind("<Configure>", self._on_popup_preview_resize, add="+")
        win.protocol("WM_DELETE_WINDOW", self._close_preview_window)
        if self._preview_src is not None:
            self._render_preview()

    def _on_popup_preview_resize(self, _event=None):
        if self._popup_resize_job:
            self.after_cancel(self._popup_resize_job)
        self._popup_resize_job = self.after(50, self._render_preview)

    def _close_preview_window(self):
        win = self._preview_window
        self._preview_window = None
        self._popup_preview_label = None
        self._popup_caption = None
        self._popup_preview_img = None
        if win:
            win.destroy()

    def _spawn_input_preview(self, video):
        if Image is None:
            return

        def work():
            self._events.put(("input_preview", video.path, engine.first_frame_preview(video)))

        threading.Thread(target=work, daemon=True).start()

    # scrub the source
    def _scrub_changed(self, value):
        if self._scrub_job:
            self.after_cancel(self._scrub_job)
        self._scrub_job = self.after(35, lambda v=value: self._scrub_fetch(v))

    def _scrub_fetch(self, value):
        self._scrub_job = None
        video = self.video
        if not video or self.job or self._player or Image is None:
            return
        self._scrub_token += 1
        tok = self._scrub_token

        def work():
            self._events.put(("scrub", tok, video.path, engine.frame_preview_at(video, value, max_side=720), int(value * 100)))

        threading.Thread(target=work, daemon=True).start()

    # before/after compare
    def _cmp_changed(self, value):
        self._cmp_pos = float(value)
        if self._cmp_pair and Image is not None:
            self._show_preview(engine.compose_compare(self._cmp_pair[0], self._cmp_pair[1], self._cmp_pos))

    # in-app playback of the finished video
    def _toggle_play(self):
        if self._player:
            self._stop_player()
            return
        info = self._last_job_info
        if not (info and self.last_out and self.last_out.exists()) or self.job:
            return
        w, h, fps = info
        self._player = engine.FramePlayer(self.last_out, w, h, fps, max_side=960)
        self._play_t0, self._play_n = time.monotonic(), 0
        self.preview_caption.configure(text=self._t("cap_play"))
        self._update_toolbar()
        self._play_tick()

    def _stop_player(self):
        if self._player:
            self._player.stop()
            self._player = None
            self._update_toolbar()

    def _play_tick(self):
        pl = self._player
        if not pl:
            return
        due = int((time.monotonic() - self._play_t0) * pl.fps)
        img = None
        while self._play_n <= due:  # catch up by dropping late frames
            f = pl.get()
            if f is None:
                break
            img = f
            self._play_n += 1
        if img is not None:
            self._show_preview(img)
        if pl.finished and pl.q.empty():  # loop
            pl.stop()
            info = self._last_job_info
            self._player = engine.FramePlayer(self.last_out, info[0], info[1], info[2], max_side=960)
            self._play_t0, self._play_n = time.monotonic(), 0
        self.after(16, self._play_tick)

    # ---------- input ----------

    def browse(self):
        paths = filedialog.askopenfilenames(title=self._t("dlg_video"), filetypes=[
            (self._t("ft_video"), "*.mp4 *.mkv *.mov *.avi *.webm *.gif"), (self._t("ft_all"), "*.*")])
        if paths:
            self._add_inputs([Path(p) for p in paths])

    def browse_dir(self):
        path = filedialog.askdirectory(title=self._t("dlg_folder"))
        if path:
            self._add_inputs([Path(path)])

    def browse_out_dir(self):
        path = filedialog.askdirectory(title=self._t("dlg_outdir"))
        if path:
            self.out_entry.delete(0, "end")
            self.out_entry.insert(0, path)
            self._save()

    def _on_drop(self, event):
        self._on_drop_leave(event)
        try:
            self._add_inputs([Path(p) for p in self.tk.splitlist(event.data)])
        except Exception:
            pass
        return event.action

    def _on_drop_enter(self, event):
        self.screen.configure(border_width=2)
        return event.action

    def _on_drop_leave(self, event):
        self.screen.configure(border_width=0)
        return getattr(event, "action", None)

    def _add_inputs(self, paths):
        paths = [p for p in paths if p.exists()]
        if not paths:
            return
        if self.job:  # busy: append to the running batch
            self.queue.extend(paths)
            self._batch_total += len(paths)
            self.log(self._t("log_queued", n=len(paths)))
            self.toast(self._t("toast_queued"), self._t("toast_queued_msg", n=len(paths)))
            self._update_sub()
            return
        first, rest = paths[0], paths[1:]
        self.queue = list(rest)
        self._batch_index = 1
        self._batch_total = len(paths) if rest else 0
        if rest:
            self.log(self._t("log_queued", n=len(rest)))
            self.toast(self._t("toast_queued"), self._t("toast_queued_msg", n=len(paths)))
        self._set_path_text(first)
        self.load_input(first)

    def _show_no_file(self):
        self.title_label.configure(text=self._t("title_none"))
        self._sub_core = self._t("sub_none_dnd" if self.has_dnd else "sub_none")
        self._sub_error = False
        self._update_sub()
        if self._preview_src is None:
            self.preview_label.configure(text=self._t("empty_title"))
            self.preview_label.place(relx=0.5, rely=0.42, anchor="center")
            self.empty_btn.place(relx=0.5, rely=0.66, anchor="center")

    def _show_video_info(self):
        v = self.video
        kind = self._t("kind_dir" if v.is_frames else "kind_video")
        audio = "" if v.is_frames else "  ·  " + self._t("audio_yes" if v.has_audio else "audio_no")
        note = "  ·  " + self._t("norm_note") if v.needs_norm else ""
        self.title_label.configure(text=v.path.name)
        self._sub_core = f"{kind}{audio}{note}"
        self._sub_error = False
        self._update_sub()

    def _update_sub(self):
        text = self._sub_core
        if self._batch_total > 1 and not self._sub_error:
            text += "  ·  " + self._t("queue_note", i=self._batch_index, n=self._batch_total)
        self.sub_label.configure(text=text, text_color=DANGER if self._sub_error else TEXT2)

    def load_input(self, path: Path):
        self._stop_player()
        try:
            if path.is_dir():
                self.video = engine.probe_image_dir(path, self._get_fps())
            else:
                self.video = engine.probe(path)
        except Exception as e:
            self.video = None
            self._sub_core = self._t("read_fail", e=e)
            self.toast(self._t("toast_read_fail"), str(e)[:140], "error")
            self._sub_error = True
            self._update_sub()
            self._refresh_summary()
            self._update_toolbar()
            return
        v = self.video
        self._remember(path)
        self.empty_btn.place_forget()
        self.preview_label.place(relx=0.5, rely=0.5, anchor="center")
        if self._preview_src is None:
            self.preview_label.configure(text=self._t("preview_ph"))
        self.retry_btn.grid_remove()
        self.last_out = None
        self._cmp_pair = None
        self.open_btn.configure(state="disabled")
        self.scrub_slider.set(0)
        self._show_video_info()
        if v.is_frames:
            self._set_fps_entry(self.fps_entry.get() or "30", editable=True)
        else:
            self._set_fps_entry(fmt_fps(v.fps_float), editable=False)
        self._fps_shown = None
        self._frames_shown = None
        self._refresh_summary(animate=True)
        self._fade_text(self.title_label, TEXT, WINDOW_BG)
        for lbl in (self.t_res, self.t_dur):
            self._fade_text(lbl, TEXT, CARD)
        self._spawn_input_preview(v)
        self._update_toolbar()

    # ---------- pipeline ----------

    def start(self, confirm=True):
        if self.job:
            return
        if not self.video:
            self.log(self._t("log_need_input"))
            self.toast(self._t("toast_need_input"), self._t("log_need_input"), "warn")
            return
        model = next(m for m in self.models if m["name"] == self.model_menu.get())
        factor = self._factor()
        out_mode = self._mode()
        out_dir = self.out_entry.get().strip() or None
        if out_dir and not Path(out_dir).is_dir():
            self.log(self._t("log_outdir", d=out_dir))
            self.toast(self._t("toast_outdir"), out_dir, "warn")
            return
        self._stop_player()
        out_path = engine.make_out_path(self.video, factor, out_mode, out_dir)
        if confirm and out_path.exists():
            self._confirm(self._t("cf_over_title"), self._t("cf_over_msg", name=out_path.name), "cf_over_ok",
                          lambda: self._launch(model, factor, out_mode, out_path), danger=True)
            return
        self._launch(model, factor, out_mode, out_path)

    def _launch(self, model, factor, out_mode, out_path):
        if self.job or not self.video:
            return
        crf = self._crf()
        self.job = engine.InterpolationJob(self.video, model, factor, out_path, crf=crf, out_mode=out_mode,
                                           want_preview=Image is not None, gpu=self.settings["gpu"] or None)
        self._job_meta = (model["name"], self.video.frame_count * factor)
        self._last_job_info = (self.video.width, self.video.height, self.video.fps_float * factor)
        self._job_ok = False
        self._cmp_pair = None
        self.last_out = None
        self._t0 = time.monotonic()
        self._cur_stage = ""
        self._stage_t0 = 0.0
        self._ended = False
        self.run_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self.open_btn.configure(state="disabled")
        self.retry_btn.grid_remove()
        self._set_progress(0.0)
        self._tint_bar(ACCENT)
        self._stage_key = "stage_prep"
        self.stage_label.configure(text=self._t("stage_prep"), text_color=TEXT)
        for lbl in (self.m_elapsed, self.m_eta, self.m_speed):
            lbl.configure(text="—")
        self._set_dot("run")
        self._update_toolbar()
        quality = f", CRF {crf}" if out_mode == "mp4" else ""
        self.log(self._t("log_start", src=self.video.path.name, dst=out_path.name, model=model["name"], f=factor, q=quality))
        threading.Thread(target=self._worker, daemon=True).start()
        self._tick_clock()

    def _tick_clock(self):
        if not self.job or self._ended:
            return
        el = time.monotonic() - self._t0
        f = self._prog_target
        self.m_elapsed.configure(text=fmt_dur(el, self.lang))
        self.m_eta.configure(text=fmt_dur(el * (1 - f) / f, self.lang) if f >= 0.08 else "—")
        self.after(500, self._tick_clock)

    def _worker(self):
        try:
            self.job.run(self._events.put)
        except engine.Cancelled:
            self._events.put(engine.Progress("Cancelled", 0.0, "Cancelled."))
        except Exception as e:
            self._events.put(engine.Progress("Error", 0.0, f"Error: {e}"))
        finally:
            self._events.put(None)  # sentinel: job finished

    def _handle_progress(self, ev: "engine.Progress"):
        self._set_progress(ev.fraction)
        self._stage_key = None
        stage = STAGE_NAMES.get(ev.stage, (ev.stage, ev.stage))[0 if self.lang == "th" else 1]
        self.stage_label.configure(text=stage, text_color=DANGER if ev.stage == "Error" else TEXT)
        if ev.message:
            self.log(tr_msg(ev.message, self.lang))
        if ev.preview is not None:
            if ev.preview_orig is not None and Image is not None:
                self._cmp_pair = (ev.preview_orig, ev.preview)
                self._show_preview(engine.compose_compare(ev.preview_orig, ev.preview, self._cmp_pos),
                                   self._t("cap_cmp", stage=stage, label=ev.preview_label))
                self._update_toolbar()
            else:
                cap = self._t("cap_frame", stage=stage, label=ev.preview_label) if ev.preview_label else stage
                self._show_preview(ev.preview, cap)

        now = time.monotonic()
        elapsed = now - self._t0
        if ev.stage != self._cur_stage:
            self._cur_stage = ev.stage
            self._stage_t0 = now
            self.m_speed.configure(text="—")
        if ev.total and ev.done > 0 and now - self._stage_t0 > 1.0:
            self.m_speed.configure(text=self._t("speed_fmt", v=f"{ev.done / (now - self._stage_t0):.1f}"))
        if ev.stage in ("Done", "Cancelled", "Error"):
            self._ended = True
            self.m_elapsed.configure(text=fmt_dur(elapsed, self.lang))
            self.m_eta.configure(text="—")
            self.m_speed.configure(text="—")

        if ev.stage == "Done":
            self._job_ok = True
            self._set_progress(1.0)
            self._set_dot("done")
            self._tint_bar(SUCCESS)
            if self.job:
                self.toast(self._t("toast_done"), self._t("toast_done_msg", name=self.job.out_path.name,
                                                          e=fmt_dur(elapsed, self.lang)), "success")
            if self.job:
                self.last_out = self.job.out_path
                self.open_btn.configure(state="normal")
                model_name, out_frames = self._job_meta
                spf = elapsed / max(1, out_frames)
                prev = self.settings["speed"].get(model_name)
                self.settings["speed"][model_name] = spf if not prev else (prev + spf) / 2
                self._add_history("done", elapsed)
                self._refresh_estimate()
            self._notify_done()
            if self.settings["open"] and not self.queue:
                self.open_output()
        elif ev.stage == "Error":
            self._set_dot("error")
            self._tint_bar(DANGER)
            self._add_history("error", elapsed)
            self.retry_btn.grid()
            detail = tr_msg(ev.message, self.lang).split("\n")[0]
            self.toast(self._t("toast_err"), detail[:160], "error", ms=7000)
        elif ev.stage == "Cancelled":
            self._set_dot("idle")
            self._add_history("cancelled", elapsed)
            self.toast(self._t("toast_cancel"), self._t("toast_cancel_msg"))

    def _job_finished(self):
        self.job = None
        self.run_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")
        self._update_toolbar()
        if self._job_ok and self.queue:
            self.after(700, self._advance_queue)
        else:
            if self._job_ok and self._batch_total > 1:
                self.toast(self._t("toast_queue_done"), self._t("toast_queue_done_msg", n=self._batch_total), "success")
                self._batch_total = 0
                self._update_sub()
            if self._job_ok and self._shutdown_after:
                self._confirm_shutdown()

    def _advance_queue(self):
        while self.queue and not self.job:
            nxt = self.queue.pop(0)
            self._batch_index += 1
            self._set_path_text(nxt)
            self.load_input(nxt)
            if self.video:
                self.start(confirm=False)
                return
        if not self.queue and self._shutdown_after and self._job_ok:
            self._confirm_shutdown()

    def _poll_events(self):
        try:
            while True:
                ev = self._events.get_nowait()
                if ev is None:
                    self._job_finished()
                elif isinstance(ev, tuple):
                    kind = ev[0]
                    if kind == "models_check":
                        self._apply_models_check(ev[1])
                        continue
                    if kind == "input_preview":
                        _, path, img = ev
                        if not self.job and not self._player and self.video and self.video.path == path and img is not None:
                            self._show_preview(img, self._t("cap_source"))
                    elif kind == "scrub":
                        _, tok, path, img, pct = ev
                        if (tok == self._scrub_token and not self.job and not self._player and img is not None
                                and self.video and self.video.path == path):
                            self._show_preview(img, self._t("cap_scrub", p=pct))
                else:
                    self._handle_progress(ev)
        except queue.Empty:
            pass
        self.after(35, self._poll_events)

    def cancel(self):
        if self.job:
            self.job.cancel()
            self.log(self._t("log_cancelling"))
            if self.queue:
                self.queue.clear()
                self._batch_total = 0
                self.log(self._t("log_queue_cleared"))
                self._update_sub()

    # ---------- finishing touches ----------

    def _notify_done(self):
        if self.settings["sound"]:
            try:
                import winsound
                winsound.MessageBeep(winsound.MB_ICONASTERISK)
            except Exception:
                try:
                    self.bell()
                except Exception:
                    pass
        if self.settings["flash"] and sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes

                class FLASHWINFO(ctypes.Structure):
                    _fields_ = [("cbSize", wintypes.UINT), ("hwnd", wintypes.HWND), ("dwFlags", wintypes.DWORD),
                                ("uCount", wintypes.UINT), ("dwTimeout", wintypes.DWORD)]

                hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
                info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, 0x0F, 5, 0)  # FLASHW_ALL | FLASHW_TIMERNOFG
                ctypes.windll.user32.FlashWindowEx(ctypes.byref(info))
            except Exception:
                pass

    def _confirm_shutdown(self):
        """60 s countdown the user can cancel; the switch is never remembered between launches."""
        if sys.platform != "win32":
            return
        self._shutdown_after = False
        win = ctk.CTkToplevel(self)
        win.title(self._t("sd_title"))
        win.geometry("360x150")
        win.resizable(False, False)
        win.configure(fg_color=WINDOW_BG)
        win.attributes("-topmost", True)
        remaining = [60]
        cancelled = [False]
        lbl = ctk.CTkLabel(win, text=self._t("sd_msg", s=60), font=self.f_body, text_color=TEXT)
        lbl.pack(pady=(26, 14))

        def stop():
            cancelled[0] = True
            win.destroy()

        ctk.CTkButton(win, text=self._t("sd_cancel"), command=stop, font=self.f_body, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, text_color="#FFFFFF", corner_radius=7).pack()
        win.protocol("WM_DELETE_WINDOW", stop)

        def tick():
            if cancelled[0]:
                return
            remaining[0] -= 1
            if remaining[0] <= 0:
                subprocess.Popen(["shutdown", "/s", "/t", "5"])
                return
            lbl.configure(text=self._t("sd_msg", s=remaining[0]))
            self.after(1000, tick)

        self.after(1000, tick)

    def open_output(self):
        if self.last_out:
            self._reveal(self.last_out)

    def _reveal(self, p: Path):
        try:
            if sys.platform == "win32":
                if p.is_file():
                    subprocess.Popen(f'explorer /select,"{p}"')
                else:
                    os.startfile(str(p))
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(p if p.is_dir() else p.parent)])
            else:
                subprocess.Popen(["xdg-open", str(p if p.is_dir() else p.parent)])
        except Exception as e:
            self.log(self._t("log_open_fail", e=e))

    # ---------- settings window ----------

    PREF_CATS = (("general", "cat_general"), ("appearance", "cat_appearance"), ("output", "cat_output"),
                 ("models", "cat_models"), ("gpu", "cat_gpu"), ("language", "cat_language"), ("about", "cat_about"))

    def open_prefs(self, cat=None):
        if cat:
            self._prefs_cat = cat
        if self._prefs is not None:
            try:
                if self._prefs.winfo_exists():
                    self._prefs.lift()
                    if cat:
                        self._prefs_show(cat)
                    return
            except Exception:
                pass
        win = ctk.CTkToplevel(self)
        self._prefs = win
        win.title(self._t("prefs_title"))
        win.geometry("700x470")
        win.minsize(580, 380)
        win.configure(fg_color=WINDOW_BG)
        win.transient(self)
        win.grid_columnconfigure(1, weight=1)
        win.grid_rowconfigure(0, weight=1)
        nav = ctk.CTkFrame(win, fg_color=SIDEBAR_BG, corner_radius=0, width=190)
        nav.grid(row=0, column=0, sticky="ns")
        nav.grid_propagate(False)
        nav.grid_columnconfigure(0, weight=1)
        self._prefs_btns = {}
        for i, (cid, key) in enumerate(self.PREF_CATS):
            b = ctk.CTkButton(nav, text=self._t(key), anchor="w", height=32, corner_radius=7, font=self.f_body,
                              fg_color="transparent", hover_color=SECONDARY, text_color=TEXT,
                              command=lambda c=cid: self._prefs_show(c))
            b.grid(row=i, column=0, sticky="ew", padx=10, pady=(12 if i == 0 else 2, 0))
            self._prefs_btns[cid] = b
        self._prefs_body = ctk.CTkScrollableFrame(win, fg_color="transparent", corner_radius=0)
        self._prefs_body.grid(row=0, column=1, sticky="nsew")
        self._prefs_body.grid_columnconfigure(0, weight=1)
        self._prefs_show(self._prefs_cat)
        self.after(60, win.lift)

    def _prefs_show(self, cid):
        self._prefs_cat = cid
        for k, b in self._prefs_btns.items():
            try:
                b.configure(fg_color=SECONDARY if k == cid else "transparent")
            except Exception:
                pass
        body = self._prefs_body
        try:
            for w in body.winfo_children():
                w.destroy()
        except Exception:
            return
        getattr(self, f"_pf_{cid}")(body)

    def _pf_card(self, body):
        c = self._card(body)
        c.grid(row=body.grid_size()[1], column=0, sticky="ew", padx=16, pady=(16, 0))
        c.grid_columnconfigure(0, weight=1)
        return c

    def _pf_note(self, body, key):
        self._label(body, key=key, font=self.f_cap, text_color=TEXT2, anchor="w", justify="left", wraplength=400).grid(
            row=body.grid_size()[1], column=0, sticky="w", padx=22, pady=(6, 0))

    def _make_lang(self, p):
        seg = self._segmented(p, ["ไทย", "English"], command=self._lang_chosen)
        seg.set("ไทย" if self.lang == "th" else "English")
        return seg

    def _make_theme(self, p):
        labels = [self._t("theme_auto"), self._t("theme_light"), self._t("theme_dark")]
        modes = ["system", "light", "dark"]
        seg = self._segmented(p, labels, command=lambda v: self._theme_chosen(modes[labels.index(v)]))
        seg.set(labels[modes.index(self.settings["theme"])])
        return seg

    def _make_gpu(self, p):
        opts = [("", self._t("gpu_auto"))] + [(str(n), self._t("gpu_n", n=n)) for n in range(3)] + [("-1", self._t("gpu_cpu"))]
        menu = ctk.CTkOptionMenu(
            p, values=[o[1] for o in opts], width=170, height=28, corner_radius=7, font=self.f_body,
            dropdown_font=self.f_body, fg_color=FIELD, button_color=FIELD, button_hover_color=SECONDARY_HOVER,
            text_color=TEXT, dropdown_fg_color=CARD, dropdown_text_color=TEXT, dropdown_hover_color=SECONDARY,
            command=lambda lab: self._gpu_chosen(next(v for v, l in opts if l == lab)))
        menu.set(next((l for v, l in opts if v == self.settings["gpu"]), opts[0][1]))
        return menu

    def _pf_general(self, body):
        card = self._pf_card(body)
        self._row(card, 0, "pf_sound", lambda p: self._switch(p, "sound"))
        last = sys.platform != "win32"
        self._row(card, 1, "pf_flash", lambda p: self._switch(p, "flash"), last=last)
        if not last:
            self._row(card, 2, "pf_shutdown", lambda p: self._switch(p, "shutdown", extra=True), last=True)
        bf = ctk.CTkFrame(body, fg_color="transparent")
        bf.grid(row=body.grid_size()[1], column=0, sticky="ew", padx=16, pady=12)
        bf.grid_columnconfigure((0, 1), weight=1, uniform="pb")
        self._button(bf, "pf_clear_recent", self._clear_recent).grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self._button(bf, "pf_reset", self._reset_settings).grid(row=0, column=1, sticky="ew", padx=(4, 0))

    def _pf_appearance(self, body):
        card = self._pf_card(body)
        self._row(card, 0, "pf_theme", self._make_theme, last=True)
        self._pf_note(body, "pf_theme_hint")

    def _pf_output(self, body):
        card = self._pf_card(body)

        def make(p):
            f = ctk.CTkFrame(p, fg_color="transparent")
            ent = self._entry(f, "pf_outdir_none", width=170)

            def refresh():
                ent.configure(state="normal")
                ent.delete(0, "end")
                ent.insert(0, self.out_entry.get().strip())
                ent.configure(state="disabled")

            def choose():
                self.browse_out_dir()
                refresh()

            def clear():
                self.out_entry.delete(0, "end")
                self._save()
                refresh()

            ent.grid(row=0, column=0, padx=(0, 6))
            self._button(f, "btn_choose", choose, width=64).grid(row=0, column=1, padx=(0, 4))
            self._button(f, "pf_outdir_clear", clear, width=52).grid(row=0, column=2)
            refresh()
            return f

        self._row(card, 0, "pf_outdir", make)
        self._row(card, 1, "pf_open", lambda p: self._switch(p, "open"), last=True)

    def _pf_models(self, body):
        card = self._pf_card(body)
        card.grid_columnconfigure(1, weight=0)
        self._model_status = {}
        default = engine.default_model(self.models)["name"]
        for i, m in enumerate(self.models):
            title = m["name"] + (f"  ·  {self._t('models_default')}" if m["name"] == default else "")
            self._label(card, title, anchor="w").grid(row=i * 2, column=0, sticky="w", padx=12, pady=7)
            st = self._label(card, self._t("models_checking"), font=self.f_small, text_color=TEXT2, anchor="e")
            st.grid(row=i * 2, column=1, sticky="e", padx=12)
            self._model_status[m["name"]] = st
            if i < len(self.models) - 1:
                self._hairline(card, i * 2 + 1)
        threading.Thread(target=self._check_models, daemon=True).start()

    def _check_models(self):
        res = {}
        for m in self.models:
            try:
                res[m["name"]] = engine.model_files_valid(m)
            except Exception:
                res[m["name"]] = False
        self._events.put(("models_check", res))

    def _apply_models_check(self, res):
        for name, ok in res.items():
            lbl = self._model_status.get(name)
            if lbl is None:
                continue
            try:
                lbl.configure(text=self._t("models_ok" if ok else "models_bad"), text_color=SUCCESS if ok else DANGER)
            except Exception:
                pass

    def _pf_gpu(self, body):
        card = self._pf_card(body)
        self._row(card, 0, "pf_gpu", self._make_gpu, last=True)
        self._pf_note(body, "pf_gpu_hint")

    def _pf_language(self, body):
        card = self._pf_card(body)
        self._row(card, 0, "pf_lang", self._make_lang, last=True)

    def _pf_about(self, body):
        card = self._pf_card(body)
        card.grid_columnconfigure(1, weight=1)
        self._label(card, "OpenFlowFrames", font=self.f_big, anchor="w").grid(
            row=0, column=0, columnspan=2, sticky="w", padx=14, pady=(14, 2))
        self._label(card, key="app_sub", font=self.f_small, text_color=TEXT2, anchor="w").grid(
            row=1, column=0, columnspan=2, sticky="w", padx=14, pady=(0, 10))
        self._hairline(card, 2)
        rows = [("FFmpeg", engine.FFMPEG.is_file()), ("rife-ncnn-vulkan", engine.RIFE_EXE.is_file())]
        for i, (name, ok) in enumerate(rows):
            r = 3 + i * 2
            self._label(card, name, anchor="w").grid(row=r, column=0, sticky="w", padx=14, pady=7)
            self._label(card, self._t("about_ok" if ok else "about_missing"), font=self.f_small,
                        text_color=SUCCESS if ok else DANGER, anchor="e").grid(row=r, column=1, sticky="e", padx=14)
            self._hairline(card, r + 1)
        self._label(card, key="about_settings", anchor="w").grid(row=7, column=0, sticky="nw", padx=14, pady=7)
        self._label(card, str(SETTINGS_PATH), font=self.f_cap, text_color=TEXT2, anchor="e", justify="right",
                    wraplength=300).grid(row=7, column=1, sticky="e", padx=14, pady=7)
        self._label(body, key="about_credits", font=self.f_cap, text_color=TEXT2, anchor="w", justify="left",
                    wraplength=420).grid(row=body.grid_size()[1], column=0, sticky="w", padx=22, pady=(10, 14))

    def _lang_chosen(self, value):
        self.lang = "th" if value == "ไทย" else "en"
        self.settings["lang"] = self.lang
        save_settings(self.settings)
        self._apply_language()
        try:  # rebuild the settings window in the new language
            self._prefs.destroy()
        except Exception:
            pass
        self._prefs_cat = "language"
        self.after(80, self.open_prefs)

    def _theme_chosen(self, mode):
        self.settings["theme"] = mode
        save_settings(self.settings)
        ctk.set_appearance_mode(mode)
        self.sb.configure(bg=self._resolve(SIDEBAR_BG))

    def _gpu_chosen(self, value):
        self.settings["gpu"] = value
        save_settings(self.settings)

    def _reset_settings(self):
        try:
            SETTINGS_PATH.unlink()
        except Exception:
            pass
        self.settings = _fresh_defaults()
        self.log(self._t("pf_reset_done"))
        self.toast(self._t("toast_reset"), self._t("pf_reset_done"), ms=3200)


def main():
    App().mainloop()


if __name__ == "__main__":
    main()
