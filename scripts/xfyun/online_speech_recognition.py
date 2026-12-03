# -*- coding:utf-8 -*-
#
#   author: iflytek
#
# Install the cloud speech dependencies from requirements.txt.
#
#  语音听写流式 WebAPI 接口调用示例 接口文档（必看）：https://doc.xfyun.cn/rest_api/语音听写（流式版）.html
#  webapi 听写服务参考帖子（必看）：http://bbs.xfyun.cn/forum.php?mod=viewthread&tid=38947&extra=
#  语音听写流式WebAPI 服务，热词使用方式：登陆开放平台https://www.xfyun.cn/后，找到控制台--我的应用---语音听写（流式）---服务管理--个性化热词，
#  设置热词
#  注意：热词只能在识别的时候会增加热词的识别权重，需要注意的是增加相应词条的识别率，但并不是绝对的，具体效果以您测试为准。
#  语音听写流式WebAPI 服务，方言试用方法：登陆开放平台https://www.xfyun.cn/后，找到控制台--我的应用---语音听写（流式）---服务管理--识别语种列表
#  可添加语种或方言，添加后会显示该方言的参数值
#  错误码链接：https://www.xfyun.cn/document/error-code （code返回错误码时必看）
# # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # #
import websocket
import datetime
import hashlib
import base64
import hmac
import json
from urllib.parse import urlencode
import time
import wave
from contextlib import ExitStack
from wsgiref.handlers import format_date_time
from datetime import datetime
from time import mktime
from concurrent.futures import ThreadPoolExecutor

STATUS_FIRST_FRAME = 0  # 第一帧的标识
STATUS_CONTINUE_FRAME = 1  # 中间帧标识
STATUS_LAST_FRAME = 2  # 最后一帧的标识

class OnlineSpeechRecognition(object):
    # 初始化
    def __init__(self, APPID, APIKey, APISecret, AudioFile, BusinessArgs):
        self.APPID = APPID
        self.APIKey = APIKey
        self.APISecret = APISecret
        self.AudioFile = AudioFile

        # 公共参数(common)
        self.CommonArgs = {"app_id": self.APPID}
        # 业务参数(business)，更多个性化参数可在官网查看
        self.BusinessArgs = BusinessArgs
        # self.BusinessArgs = {"domain": "iat", "language": "zh_cn", "accent": "mandarin", "vinfo":1,"vad_eos":10000}

    # 生成url
    def create_url(self):
        url = 'wss://ws-api.xfyun.cn/v2/iat'
        # 生成RFC1123格式的时间戳
        now = datetime.now()
        date = format_date_time(mktime(now.timetuple()))

        # 拼接字符串
        signature_origin = "host: " + "ws-api.xfyun.cn" + "\n"
        signature_origin += "date: " + date + "\n"
        signature_origin += "GET " + "/v2/iat " + "HTTP/1.1"
        # 进行hmac-sha256进行加密
        signature_sha = hmac.new(self.APISecret.encode('utf-8'), signature_origin.encode('utf-8'),
                                 digestmod=hashlib.sha256).digest()
        signature_sha = base64.b64encode(signature_sha).decode(encoding='utf-8')

        authorization_origin = "api_key=\"%s\", algorithm=\"%s\", headers=\"%s\", signature=\"%s\"" % (
            self.APIKey, "hmac-sha256", "host date request-line", signature_sha)
        authorization = base64.b64encode(authorization_origin.encode('utf-8')).decode(encoding='utf-8')
        # 将请求的鉴权参数组合为字典
        v = {
            "authorization": authorization,
            "date": date,
            "host": "ws-api.xfyun.cn"
        }
        # 拼接鉴权参数，生成url
        url = url + '?' + urlencode(v)
        # print("date: ",date)
        # print("v: ",v)
        # 此处打印出建立连接时候的url,参考本demo的时候可取消上方打印的注释，比对相同参数时生成的url与自己代码生成的url是否一致
        # print('websocket url :', url)
        return url


# 收到websocket消息的处理
def on_message(ws, message, parts):
    try:
        reply = json.loads(message)
        if reply["code"] != 0:
            print("sid:%s call error:%s code is:%s" % (reply["sid"], reply["message"], reply["code"]))
            return
        for words in reply["data"]["result"]["ws"]:
            parts.extend(item["w"] for item in words["cw"])
    except (KeyError, TypeError, ValueError) as exc:
        print("Invalid recognition response:", exc)


# 收到websocket错误的处理
def on_error(ws, error):
    print("### error:", error)


# 收到websocket关闭的处理
def on_close(ws, status=None, reason=None):
    print("### closed ###")


# 收到websocket连接建立的处理
def send_audio(ws, parameters, read_audio):
    status = STATUS_FIRST_FRAME
    try:
        while True:
            chunk = read_audio(8000)
            if not chunk:
                status = STATUS_LAST_FRAME
            frame = {"data": {"status": status, "format": "audio/L16;rate=16000",
                              "audio": base64.b64encode(chunk).decode("ascii"), "encoding": "raw"}}
            if status == STATUS_FIRST_FRAME:
                frame.update(common=parameters.CommonArgs, business=parameters.BusinessArgs)
            ws.send(json.dumps(frame))
            if status == STATUS_LAST_FRAME:
                time.sleep(1)
                break
            status = STATUS_CONTINUE_FRAME
            time.sleep(0.04)
    finally:
        ws.close()


def run_speech_recognition(APPID, APISecret, APIKey,BusinessArgs,AudioFile,):
    time1 = datetime.now()
    # 创建实例，并配置所需参数
    wsParam = OnlineSpeechRecognition(APPID=APPID, APISecret=APISecret,
                                      APIKey=APIKey,
                                      BusinessArgs=BusinessArgs,
                                      AudioFile=AudioFile,)

    websocket.enableTrace(False) # 关闭 WebSocket 调试信息的输出

    wsUrl = wsParam.create_url() # 生成 WebSocket 连接的 URL

    # 创建 WebSocket 客户端应用，设置回调函数
    parts = []
    ws = websocket.WebSocketApp(
        wsUrl,                  # WebSocket 服务器的 URL
        on_message=lambda ws, message: on_message(ws, message, parts),  # 处理收到消息的回调函数
        on_error=on_error,      # 处理错误的回调函数
        on_close=on_close
    )
    with ExitStack() as files:
        audio = files.enter_context(open(AudioFile, "rb"))
        header = audio.read(12)
        audio.seek(0)
        read_audio = audio.read
        if header[:4] == b"RIFF" and header[8:] == b"WAVE":
            wav = files.enter_context(wave.open(audio, "rb"))
            if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (16000, 1, 2):
                raise ValueError("Recognition requires 16 kHz mono 16-bit PCM")
            def read_audio(size):
                return wav.readframes(size // 2)
        with ThreadPoolExecutor(max_workers=1) as uploader:
            sent = None

            def on_open(connection):
                nonlocal sent
                sent = uploader.submit(send_audio, connection, wsParam, read_audio)

            ws.on_open = on_open
            ws.run_forever()
            if sent is not None:
                sent.result()
    time2 = datetime.now()
    print(time2-time1)

    return "".join(parts)
