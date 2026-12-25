package io.github.greenhouse;

import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import androidx.core.content.FileProvider;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.math.BigInteger;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Locale;

/** 在线更新的原生部分。下载、签名校验和版本管理见 src/lib/update.ts。成员变量仅在主线程中读写 */
@CapacitorPlugin(name = "Update")
public class UpdatePlugin extends Plugin {
    /** 新版本须在该时限内完成首帧绘制，ms */
    private static final int LIMIT = 15000;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Runnable restore = this::restore;
    private boolean front;                                                              // 应用是否位于前台
    private String before;                                                              // 切换前的网页目录
    private boolean failed;                                                             // 新版本未能显示，已恢复原版本
    private Intent later;                                                               // 返回前台后打开的安装界面

    /** 切换到 path 目录中的网页文件并重新加载。新版本未能在时限内显示时，恢复切换前的版本，网页再次调用时返回 ok 为 false */
    @PluginMethod
    public void start(PluginCall call) {
        String path = call.getString("path");
        main.post(() -> {
            if (path == null || !new File(path, "index.html").isFile()) {
                call.reject("更新文件不存在");
                return;
            }
            boolean ok = !failed;
            failed = false;
            call.resolve(new JSObject().put("ok", ok));
            if (!ok) return;
            if (before == null || ScreenPlugin.ready) before = bridge.getServerBasePath();     // 首帧绘制之前可能重复调用，保留首次的记录
            ScreenPlugin.ready = false;
            bridge.setServerBasePath(path);
            count();
        });
    }

    /** 网页仅在前台绘制，因此只在前台计时，返回前台后重新开始 */
    private void count() {
        main.removeCallbacks(restore);
        if (front && before != null && !ScreenPlugin.ready) main.postDelayed(restore, LIMIT);
    }

    private void restore() {
        if (ScreenPlugin.ready) return;
        if (before.startsWith("/")) bridge.setServerBasePath(before);
        else bridge.setServerAssetPath(before);                                         // 安装包内置的版本
        before = null;
        failed = true;
    }

    /** 由系统安装缓存目录中的安装包 file。文件不存在或校验和与 sha256 不符时，返回 ok 为 false。首次使用时，系统会要求用户允许本应用安装应用 */
    @PluginMethod
    public void install(PluginCall call) {
        Context app = getContext();
        File apk = new File(app.getCacheDir(), call.getString("file", ""));
        if (!sum(apk).equals(call.getString("sha256"))) {
            call.resolve(new JSObject().put("ok", false));
            return;
        }
        Uri uri = FileProvider.getUriForFile(app, app.getPackageName() + ".fileprovider", apk);
        Intent view = new Intent(Intent.ACTION_VIEW).setDataAndType(uri, "application/vnd.android.package-archive")
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
        main.post(() -> {
            if (!front) later = view;                                                   // 系统不允许应用在后台打开界面
            else if (!open(view)) {
                call.reject("系统不支持安装应用");
                return;
            }
            call.resolve(new JSObject().put("ok", true));
        });
    }

    private boolean open(Intent view) {
        try {
            getActivity().startActivity(view);
            return true;
        } catch (ActivityNotFoundException e) {
            return false;
        }
    }

    /** 文件的 SHA-256。文件无法读取时，返回值不与任何校验和相等 */
    private static String sum(File file) {
        try (InputStream in = new FileInputStream(file)) {
            MessageDigest d = MessageDigest.getInstance("SHA-256");
            byte[] b = new byte[1 << 16];
            for (int n; (n = in.read(b)) > 0; ) d.update(b, 0, n);
            return String.format(Locale.ROOT, "%064x", new BigInteger(1, d.digest()));
        } catch (IOException | NoSuchAlgorithmException e) {
            return "无法读取";
        }
    }

    @Override
    protected void handleOnResume() {
        front = true;
        count();
        if (later != null) open(later);
        later = null;
    }

    @Override
    protected void handleOnPause() {
        front = false;
        main.removeCallbacks(restore);
    }

    @Override
    protected void handleOnDestroy() {
        main.removeCallbacksAndMessages(null);
    }
}
