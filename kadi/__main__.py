import os
import uvicorn
if __name__=="__main__":
    uvicorn.run("kadi.api:app",host="127.0.0.1",port=int(os.environ.get("KADI_PORT","8000")),reload=False)

