# -*- coding:utf-8 -*-
#
#   author: iflytek
#
# Install the cloud speech dependencies from requirements.txt.
#   合成小语种需要传输小语种文本、使用小语种发音人vcn、tte=unicode以及修改文本编码方式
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
from tempfile import TemporaryDirectory
from wsgiref.handlers import format_date_time
from datetime import datetime
from time import mktime
import os


STATUS_FIRST_FRAME = 0  # 第一帧的标识
STATUS_CONTINUE_FRAME = 1  # 中间帧标识
STATUS_LAST_FRAME = 2  # 最后一帧的标识


class OnlineSpeechSynthesis(object):
    # 初始化
    def __init__(self, APPID, APIKey, APISecret, Text, BusinessArgs):
        self.APPID = APPID
        self.APIKey = APIKey
        self.APISecret = APISecret
        self.Text = Text

        # 公共参数(common)
        self.CommonArgs = {"app_id": self.APPID}
        # 业务参数(business)，更多个性化参数可在官网查看
        self.BusinessArgs = BusinessArgs
        # self.BusinessArgs = {"aue": "raw", "auf": "audio/L16;rate=16000", "vcn": "xiaoyan", "tte": "utf8"}
        self.Data = {"status": 2, "text": str(base64.b64encode(self.Text.encode('utf-8')), "UTF8")}
        #使用小语种须使用以下方式，此处的unicode指的是 utf16小端的编码方式，即"UTF-16LE"”
        #self.Data = {"status": 2, "text": str(base64.b64encode(self.Text.encode('utf-16')), "UTF8")}

    # 生成url
    def create_url(self):
        host = "tts-api.xfyun.cn"
        url = f"wss://{host}/v2/tts"
        # 生成RFC1123格式的时间戳
        now = datetime.now()
        date = format_date_time(mktime(now.timetuple()))

        # 拼接字符串
        signature_origin = "host: " + host + "\n"
        signature_origin += "date: " + date + "\n"
        signature_origin += "GET " + "/v2/tts " + "HTTP/1.1"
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
            "host": host
        }
        # 拼接鉴权参数，生成url
        url = url + '?' + urlencode(v)
        # print("date: ",date)
        # print("v: ",v)
        # 此处打印出建立连接时候的url,参考本demo的时候可取消上方打印的注释，比对相同参数时生成的url与自己代码生成的url是否一致
        # print('websocket url :', url)
        return url

def run_speech_synthesis(APPID, APISecret, APIKey, Text, BusinessArgs,pcm_file='demo.pcm'):
    # 创建实例，并配置所需参数
    wsParam = OnlineSpeechSynthesis(APPID=APPID, APISecret=APISecret,
                                    APIKey=APIKey,
                                    Text=Text,
                                    BusinessArgs=BusinessArgs)

    websocket.enableTrace(False) # 关闭 WebSocket 调试信息的输出

    wsUrl = wsParam.create_url() # 生成 WebSocket 连接的 URL

    request = json.dumps({"common": wsParam.CommonArgs, "business": wsParam.BusinessArgs,
                          "data": wsParam.Data})
    complete = False
    failure = None

    def fail(ws, error):
        nonlocal failure
        if not complete and failure is None:
            failure = error
        ws.close()

    def send_text(ws):
        try:
            ws.send(request)
        except Exception as exc:
            fail(ws, exc)

    def receive(ws, message):
        nonlocal complete
        try:
            reply = json.loads(message)
            if reply["code"] != 0:
                raise RuntimeError("iFLYTEK synthesis error %s: %s" % (reply["code"], reply["message"]))
            data = reply["data"]
            output.write(base64.b64decode(data["audio"], validate=True))
            if data["status"] == STATUS_LAST_FRAME:
                complete = True
                ws.close()
        except (KeyError, TypeError, ValueError, RuntimeError, OSError) as exc:
            fail(ws, exc)

    # Stage beside the destination so a complete response can replace it atomically.
    with TemporaryDirectory(dir=os.path.dirname(os.path.abspath(pcm_file))) as directory:
        staged = os.path.join(directory, "reply.pcm")
        with open(staged, "wb") as output:
            ws = websocket.WebSocketApp(wsUrl, on_open=send_text, on_message=receive, on_error=fail)
            ws.run_forever()
            if failure is not None:
                raise RuntimeError("Speech synthesis failed: %s" % failure)
            if not complete or not output.tell():
                raise RuntimeError("Speech synthesis ended without a complete audio response")
        os.replace(staged, pcm_file)
