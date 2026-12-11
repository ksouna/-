/* 摄像头抓拍组件：开启摄像头 -> 抓拍 -> 返回图片 Blob（供 Ajax 上传） */

window.GateCamera = class GateCamera {
    constructor(options) {
        this.stage = document.getElementById(options.stageId);
        this.video = document.getElementById(options.videoId);
        this.canvas = document.getElementById(options.canvasId);
        this.snapshot = document.getElementById(options.snapshotId);
        this.placeholder = document.getElementById(options.placeholderId);
        this.stream = null;
        this.hasPhoto = false;
    }

    get live() {
        return !!(this.stream && this.video.srcObject);
    }

    async start() {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
            throw new Error('当前浏览器不支持摄像头，请改用上传图片方式');
        }
        this.stream = await navigator.mediaDevices.getUserMedia({
            video: { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: 'environment' },
            audio: false
        });
        this.video.srcObject = this.stream;
        await this.video.play().catch(function () {});
        this.stage.classList.add('live');
        this.stage.classList.remove('has-photo');
        this.hasPhoto = false;
        if (this.placeholder) this.placeholder.style.display = 'none';
    }

    stop() {
        if (this.stream) {
            this.stream.getTracks().forEach(function (track) { track.stop(); });
            this.stream = null;
        }
        this.video.srcObject = null;
        this.stage.classList.remove('live');
    }

    /** 抓拍当前画面，返回 Blob（jpeg） */
    capture() {
        return new Promise((resolve, reject) => {
            if (!this.live) {
                reject(new Error('摄像头还没有开启，请先点击“开启摄像头”，或上传一张车头照片'));
                return;
            }
            const width = this.video.videoWidth || 1280;
            const height = this.video.videoHeight || 720;
            this.canvas.width = width;
            this.canvas.height = height;
            this.canvas.getContext('2d').drawImage(this.video, 0, 0, width, height);
            this.canvas.toBlob(function (blob) {
                if (blob) resolve(blob); else reject(new Error('抓拍失败，请重试'));
            }, 'image/jpeg', 0.92);
        });
    }

    /** 用返回的抓拍图替换画面 */
    showPhoto(url) {
        if (!url || !this.snapshot) return;
        this.snapshot.src = url;
        this.stage.classList.add('has-photo');
        this.stage.classList.remove('live');
        this.hasPhoto = true;
        if (this.placeholder) this.placeholder.style.display = 'none';
    }

    /** 本地选择图片时预览 */
    showLocalFile(file) {
        if (!file) return;
        const url = URL.createObjectURL(file);
        this.showPhoto(url);
    }

    reset() {
        this.hasPhoto = false;
        if (this.snapshot) this.snapshot.removeAttribute('src');
        this.stage.classList.remove('has-photo');
        if (this.placeholder) this.placeholder.style.display = '';
        if (this.live) {
            this.stage.classList.add('live');
        }
    }
};
