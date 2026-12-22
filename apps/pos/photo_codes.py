"""Read-only evidence-photo decoding. Never repair or infer barcode contents."""
import io
import time
import re

from PIL import Image, ImageOps, UnidentifiedImageError


def classify_format(value):
    """Use the decoder's reported symbology; do not classify from payload shape."""
    key=re.sub(r'[^a-z0-9]','',str(value).rsplit('.',1)[-1].lower())
    qr={'qrcode':'QR','qr':'QR','microqrcode':'Micro QR','rmqrcode':'rMQR'}
    matrix={'datamatrix':'Data Matrix','aztec':'Aztec','azteccode':'Aztec',
            'pdf417':'PDF417','micropdf417':'Micro PDF417','maxicode':'MaxiCode'}
    linear={'code39':'Code 39','code39extended':'Code 39 Extended','code93':'Code 93',
            'code128':'Code 128','codabar':'Codabar','ean8':'EAN-8','ean13':'EAN-13',
            'upca':'UPC-A','upce':'UPC-E','upceanextension':'UPC/EAN Extension',
            'itf':'ITF','itf14':'ITF-14','databar':'GS1 DataBar','databarexpanded':'GS1 DataBar Expanded',
            'databarlimited':'GS1 DataBar Limited','rss14':'GS1 DataBar','rssexpanded':'GS1 DataBar Expanded',
            'code32':'Code 32','dxfilmedge':'DX Film Edge','dxfilmedgecode':'DX Film Edge'}
    if key in qr:return {'kind':'qr','format_label':qr[key]}
    if key in matrix:return {'kind':'2d','format_label':matrix[key]}
    if key in linear:return {'kind':'barcode','format_label':linear[key]}
    return {'kind':'unknown','format_label':str(value).rsplit('.',1)[-1]}


def decode_photo(data, *, budget_seconds=6):
    # Prepared-photo callers already decoded EXIF/RGB; reuse those pixels.
    if isinstance(data,Image.Image):
        if data.width*data.height>25_000_000:raise ValueError('Ảnh tối đa 25 megapixel.')
        image=data if data.mode=='RGB' else ImageOps.exif_transpose(data).convert('RGB')
    else:
        image=load_photo_image(data)
    return _decode_image(image, budget_seconds=budget_seconds)


def load_photo_image(data):
    try:
        with Image.open(io.BytesIO(data)) as source:
            if source.width*source.height>25_000_000:
                raise ValueError('Ảnh tối đa 25 megapixel.')
            image=ImageOps.exif_transpose(source)
            if image.mode in ('RGBA','LA') or 'transparency' in image.info:
                rgba=image.convert('RGBA');image=Image.new('RGB',rgba.size,'white')
                image.paste(rgba,mask=rgba.getchannel('A'))
            else:image=image.convert('RGB')
            image.load()
    except (UnidentifiedImageError,OSError,Image.DecompressionBombError) as exc:
        raise ValueError('Không đọc được ảnh. Chọn JPEG/PNG hoặc chụp lại.') from exc
    return image


def _decode_image(image, *, budget_seconds=6):
    import zxingcpp
    import cv2
    import numpy as np
    deadline=time.monotonic()+max(.5,min(6,budget_seconds))
    codes={}
    detected_count=0

    def add(text,kind,engine,symbology=None):
        # A green badge requires a successful decoder result, not merely a detected box.
        if not text:return
        info=classify_format(kind)
        if info['kind']=='unknown' and symbology:
            info['kind']=classify_format(symbology)['kind']
        key=(info['format_label'],text)
        codes.setdefault(key,{'text':text[:8192],'format':kind,'engine':engine,**info})

    def zxing(candidate):
        nonlocal detected_count
        found=[result for result in zxingcpp.read_barcodes(candidate,try_rotate=True,try_downscale=True,
                try_invert=True,text_mode=zxingcpp.TextMode.Plain) if result.valid and result.text]
        detected_count=max(detected_count,len(found))
        for result in found:add(result.text,str(result.format),'ZXing-C++',str(result.format.symbology))
        # One pass searches all symbologies and reports all decoded instances.
        # Do not keep hunting for QR for six seconds after a barcode is already read.
        return bool(codes)

    def response():
        return {'codes':list(codes.values())[:32],
                'has_qr':any('QR' in c['format'].upper() for c in codes.values()),
                'detected_count':max(detected_count,len(codes)),
                'multiple':max(detected_count,len(codes))>1,
                'budget_exhausted':time.monotonic()>deadline}

    # Read the original pixels before any resizing: small codes lose modules when downscaled.
    if zxing(image):return response()
    gray=cv2.cvtColor(np.asarray(image),cv2.COLOR_RGB2GRAY)
    # Uniform frames have no printed code; avoid all expensive enhancement passes.
    if int(gray.max())-int(gray.min())<8:return response()
    small=gray
    if max(gray.shape)>2400:
        scale=2400/max(gray.shape);small=cv2.resize(gray,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA)
    enhanced=cv2.createCLAHE(clipLimit=2.0,tileGridSize=(8,8)).apply(small)
    sharpened=cv2.addWeighted(small,1.6,cv2.GaussianBlur(small,(0,0),1),-.6,0)
    candidates=[small,enhanced,sharpened,
        cv2.copyMakeBorder(small,40,40,40,40,cv2.BORDER_CONSTANT,value=255),
        cv2.threshold(enhanced,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)[1],
        cv2.adaptiveThreshold(enhanced,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY,31,9)]
    if max(small.shape)<1400:
        candidates.append(cv2.resize(small,None,fx=2,fy=2,interpolation=cv2.INTER_CUBIC))
    for candidate in candidates:
        if time.monotonic()>deadline:break
        if zxing(candidate):return response()
    detector=cv2.QRCodeDetector()
    if time.monotonic()<deadline:
        try:
            _,texts,points,_=detector.detectAndDecodeMulti(small)
            detected_count=max(detected_count,sum(bool(text) for text in texts))
            for text in texts:
                if text:add(text,'QRCode','OpenCV')
            if codes:return response()
            # Rectify detected quadrilaterals, then let ZXing retry with a white margin.
            if points is not None:
                for corners in points[:8]:
                    if time.monotonic()>deadline:break
                    corners=np.asarray(corners,dtype=np.float32)
                    side=max(80,min(1600,int(max(np.linalg.norm(corners[i]-corners[(i+1)%4]) for i in range(4))*2)))
                    target=np.array([[0,0],[side-1,0],[side-1,side-1],[0,side-1]],dtype=np.float32)
                    warped=cv2.warpPerspective(small,cv2.getPerspectiveTransform(corners,target),(side,side),borderValue=255)
                    if zxing(cv2.copyMakeBorder(warped,32,32,32,32,cv2.BORDER_CONSTANT,value=255)):return response()
        except cv2.error:pass
    # Overlapping original-resolution tiles help tiny codes in wide photographs.
    height,width=gray.shape
    tile_h,tile_w=max(1,int(height*.6)),max(1,int(width*.6))
    for y in (0,(height-tile_h)//2,height-tile_h):
        for x in (0,(width-tile_w)//2,width-tile_w):
            if time.monotonic()>deadline:return response()
            tile=gray[y:y+tile_h,x:x+tile_w]
            if zxing(tile):return response()
            if time.monotonic()<deadline:
                enhanced_tile=cv2.createCLAHE(clipLimit=2.0,tileGridSize=(8,8)).apply(tile)
                if zxing(enhanced_tile):return response()
    if time.monotonic()<deadline:
        try:
            text,_,_=detector.detectAndDecodeCurved(small)
            if text:add(text,'QRCode','OpenCV curved')
        except cv2.error:pass
    return response()
