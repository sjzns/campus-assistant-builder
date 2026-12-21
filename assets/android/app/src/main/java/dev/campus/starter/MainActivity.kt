package dev.campus.starter

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.res.Configuration
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Bundle
import android.util.AtomicFile
import android.util.JsonReader
import android.util.JsonToken
import android.view.Gravity
import android.view.ViewGroup
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import org.json.JSONObject
import java.io.File
import java.io.InputStream
import java.time.LocalDate
import java.time.ZoneId
import java.time.temporal.ChronoUnit
import java.util.concurrent.Executors
import kotlin.math.roundToInt

private const val MAX_BYTES = 1_048_576
private const val PICK = 42
private val disk = Executors.newSingleThreadExecutor()
private data class Lesson(
    val day: LocalDate, val start: Int, val end: Int,
    val code: String, val title: String, val teacher: String, val room: String
)

private fun InputStream.bounded(): ByteArray {
    val bytes = ByteArray(MAX_BYTES + 1)
    var offset = 0
    while (offset < bytes.size) {
        val size = read(bytes, offset, bytes.size - offset)
        if (size < 0) break
        require(size > 0)
        offset += size
    }
    require(offset in 1..MAX_BYTES)
    return bytes.copyOf(offset)
}

// Flat objects only. Reject unknown and duplicate fields, truncated files and wrong calendar versions.
private class CalendarSpec(val config: JSONObject) {
    val monday: LocalDate = LocalDate.parse(config.getString("first_monday"))
    val weeks = config.getInt("weeks")
    val slots = config.getJSONArray("periods")
    val zone: ZoneId = ZoneId.of(config.getString("timezone"))
    fun week(day: LocalDate) = Math.floorDiv(ChronoUnit.DAYS.between(monday, day), 7L).toInt() + 1
    fun times(course: Lesson): String = slots.getJSONArray(course.start - 1).getString(0) +
        " – " + slots.getJSONArray(course.end - 1).getString(1)

    private fun JsonReader.text(): String {
        require(peek() == JsonToken.STRING)
        return nextString().also { s ->
            require(s.length <= 144 && s.none { it.isISOControl() || it in '\u202a'..'\u202e' || it in '\u2066'..'\u2069' })
        }
    }

    private fun JsonReader.lesson(): Lesson {
        val fields = mutableMapOf<String, String>()
        beginObject()
        while (hasNext()) {
            val key = nextName()
            require(key !in fields)
            fields[key] = when (key) {
                "date", "code", "title", "teacher", "room" -> text()
                "start", "end" -> {
                    require(peek() == JsonToken.NUMBER)
                    nextString().also { require(it.toInt() in 1..slots.length()) }
                }
                else -> error("unexpected column")
            }
        }
        endObject()
        val day = LocalDate.parse(fields.getValue("date"))
        val a = fields.getValue("start").toInt()
        val b = fields.getValue("end").toInt()
        require(week(day) in 1..weeks && a <= b)
        require(!config.getJSONObject("exceptions").run { has(day.toString()) && isNull(day.toString()) })
        require(fields.getValue("title").isNotBlank() && fields.getValue("code").isNotBlank())
        return Lesson(day, a, b, fields.getValue("code"), fields.getValue("title"),
            fields.getValue("teacher"), fields.getValue("room"))
    }

    fun parse(bytes: ByteArray): List<Lesson> {
        val expected = mapOf("format" to "campus-local-1", "school" to config.getString("id"),
            "term" to config.getString("term"), "calendar_id" to config.getString("calendar_id"))
        val seen = mutableSetOf<String>()
        val items = mutableSetOf<Lesson>()
        JsonReader(bytes.decodeToString(throwOnInvalidSequence = true).reader()).use { reader ->
            reader.beginObject()
            while (reader.hasNext()) {
                val key = reader.nextName()
                require(seen.add(key))
                if (key == "events") {
                    reader.beginArray()
                    while (reader.hasNext()) require(items.size < 3000 && items.add(reader.lesson()))
                    reader.endArray()
                } else require(reader.text() == expected.getValue(key))
            }
            reader.endObject()
            require(reader.peek() == JsonToken.END_DOCUMENT && seen == expected.keys + "events" && items.isNotEmpty())
        }
        return items.sortedWith(compareBy({ it.day }, { it.start }, { it.end }, { it.code }))
    }
}

@Suppress("DEPRECATION")
class MainActivity : Activity() {
    private lateinit var spec: CalendarSpec
    private val storage by lazy { AtomicFile(File(noBackupFilesDir, "personal-schedule.json")) }
    private lateinit var page: LinearLayout
    private var lessons: List<Lesson> = emptyList()
    private var selected = 1
    private var busy = false
    private var warning = ""
    private val dark get() = resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES
    private val paper get() = if (dark) 0xff203332.toInt() else 0xffedf7f2.toInt()
    private val accent get() = if (dark) 0xff96e4cc.toInt() else 0xff076354.toInt()
    private fun dp(value: Int) = (resources.displayMetrics.density * value).roundToInt()

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        if (dark) setTheme(android.R.style.Theme_Material_NoActionBar)
        spec = CalendarSpec(JSONObject(assets.open("school.json").bufferedReader().use { it.readText() }))
        selected = (state?.getInt("week") ?: spec.week(LocalDate.now(spec.zone))).coerceIn(1, spec.weeks)
        page = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(18), dp(20), dp(18), dp(32))
        }
        setContentView(ScrollView(this).apply {
            isFillViewport = true
            fitsSystemWindows = true
            addView(page, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
        })
        task("本地文件无法读取，请先检查原文件。") {
            val local = try {
                storage.openRead().use { it.bounded() }
            } catch (ex: java.io.FileNotFoundException) {
                if (storage.baseFile.exists()) throw ex
                null
            }
            val result = local?.let { spec.parse(it) }.orEmpty()
            return@task { lessons = result }
        }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        outState.putInt("week", selected)
        super.onSaveInstanceState(outState)
    }

    private fun task(error: String, action: () -> () -> Unit) {
        if (busy) return
        busy = true
        draw()
        disk.execute {
            val applyResult = try { action() } catch (_: Exception) { null }
            runOnUiThread {
                if (!isDestroyed && !isFinishing) {
                    busy = false
                    if (applyResult == null) warning = error
                    else { warning = ""; applyResult() }
                    draw()
                }
            }
        }
    }

    private fun open(uri: Uri) {
        if (uri.scheme != "content") return
        task("导入未通过。请核对学校、校历和文件格式，原课表保留。") {
            val bytes = requireNotNull(contentResolver.openInputStream(uri)).use { it.bounded() }
            val candidate = spec.parse(bytes)
            return@task {
                val summary = "${candidate.size} 次课，从 ${candidate.first().day} 到 ${candidate.last().day}。\n" +
                    "首课 · ${candidate.first().title}\n请确认来源。替换后只在此设备保存一个人的课表。"
                confirm("确认导入课表？", summary, "替换") {
                    task("保存失败，请检查空间并重新打开应用。") save@{
                        val stream = storage.startWrite()
                        try {
                            stream.write(bytes)
                            storage.finishWrite(stream)
                        } catch (ex: Exception) {
                            storage.failWrite(stream)
                            throw ex
                        }
                        require(storage.openRead().use { it.bounded() }.contentEquals(bytes))
                        return@save { lessons = candidate; selected = spec.week(candidate.first().day) }
                    }
                }
            }
        }
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == PICK && resultCode == RESULT_OK) data?.data?.let { open(it) }
    }

    private fun confirm(title: String, detail: String, action: String, ok: () -> Unit) {
        AlertDialog.Builder(this).setTitle(title).setMessage(detail)
            .setNegativeButton("取消", null).setPositiveButton(action) { _, _ -> ok() }.show()
    }

    private fun LinearLayout.line(label: String, size: Int, strong: Boolean = false) {
        addView(TextView(context).apply {
            text = label
            textSize = size.toFloat()
            setPadding(0, dp(3), 0, dp(3))
            if (strong) { setTextColor(accent); setTypeface(typeface, Typeface.BOLD) }
        })
    }

    private fun actions(vararg options: Pair<String, () -> Unit>) {
        page.addView(LinearLayout(this).apply {
            gravity = Gravity.CENTER
            options.forEach { (label, act) ->
                addView(Button(context).apply {
                    text = label
                    isAllCaps = false
                    setOnClickListener { act() }
                }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            }
        })
    }

    private fun draw() {
        page.removeAllViews()
        val p = spec.config
        page.line(p.getString("name") + " · " + p.getString("campus"), 21, true)
        page.line(p.getString("term") + "   /   非官方 · 仅本机", 13)
        if (busy) { page.line("正在读取或保存…", 15); return }
        if (warning.isNotEmpty()) page.line(warning, 15)
        actions("导入课表" to {
            val picker = Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                .setType("*/*").putExtra(Intent.EXTRA_LOCAL_ONLY, true)
            try { startActivityForResult(picker, PICK) } catch (_: android.content.ActivityNotFoundException) {
                Toast.makeText(this, "没有可用的文件选择器", Toast.LENGTH_SHORT).show()
            }
        }, "清除副本" to {
            confirm("清除本机课表？", "仅清除此应用的课表副本，导入源文件仍会保留。", "清除") {
                task("清除失败，请重试。") {
                    storage.delete()
                    require(!storage.baseFile.exists())
                    return@task { lessons = emptyList() }
                }
            }
        })
        if (lessons.isEmpty()) {
            page.line("从本地文件开始", 19, true)
            page.line("请选择本校配置生成的 JSON 文件。先在电脑上用虚构数据试导入。请勿选择账号凭据或他人资料。", 15)
            return
        }
        val today = LocalDate.now(spec.zone)
        val current = spec.week(today)
        val start = spec.monday.plusWeeks(selected - 1L)
        page.line("第 $selected 周   ·   $start", 19, true)
        if (current !in 1..spec.weeks) page.line("今天不在该学期内，当前仅浏览历史或未来安排。", 14)
        actions("上一周" to { selected = maxOf(1, selected - 1); draw() },
            (if (current in 1..spec.weeks) "本周" else "首周") to {
                selected = if (current in 1..spec.weeks) current else 1
                draw()
            }, "下一周" to { selected = minOf(spec.weeks, selected + 1); draw() })
        val days = lessons.filter { spec.week(it.day) == selected }.groupBy { it.day }
        if (days.isEmpty()) page.line("本周未安排课程", 16)
        for ((day, items) in days) {
            val heading = "周${"一二三四五六日"[day.dayOfWeek.value - 1]}  ${day.monthValue} 月 ${day.dayOfMonth} 日"
            page.line(heading + (if (day == today) "  ·  今天" else ""), 16, true)
            items.forEach { e ->
                val clash = items.any { other -> other !== e && other.start <= e.end && other.end >= e.start }
                val periods = if (e.start == e.end) "第 ${e.start} 节" else "第 ${e.start}–${e.end} 节"
                val card = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    setPadding(dp(16), dp(9), dp(16), dp(9))
                    background = GradientDrawable().apply { setColor(paper); cornerRadius = dp(16).toFloat() }
                    line(spec.times(e) + "  ·  " + periods + if (clash) "  ·  时间重叠" else "", 13)
                    line(e.title, 18, true)
                    line(listOf(e.teacher.ifBlank { "未注明教师" }, e.room).filter { it.isNotBlank() }.joinToString("  ·  "), 15)
                }
                page.addView(card, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(9) })
            }
        }
    }
}
