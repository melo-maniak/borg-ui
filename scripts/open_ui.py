import socket, json
socket.socket(2,2).sendto(json.dumps({'cmd':'open'}).encode(),('127.0.0.1',9879))
